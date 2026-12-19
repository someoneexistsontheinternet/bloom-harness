import asyncio
import fcntl
import json

import pytest

from bloom_safari.tabs import TabPage, TabPool
from bloom_safari.safari import lease


class Native:
    """Model the bridge's ownership checks, including delayed effect receipts."""

    def __init__(self, root):
        self.web = root / "web/tabs"
        self.web.mkdir(parents=True)
        self.windows = {}
        self.calls = []
        self.opened = asyncio.Event()
        self.open_ack = None
        self.maximum_height = None

    async def call(self, action, *args):
        self.calls.append((action, args))
        if action == "open":
            token, count = args
            ident = len(self.windows) + 1
            self.windows[ident] = {
                "token": token,
                "count": count,
                "slots": {},
                "width": 512,
                "height": 950,
            }
            self.opened.set()
            if self.open_ack:
                await self.open_ack.wait()
            return str(ident)
        if action == "quit-if-empty":
            return "preserved" if self.windows else "quit"
        ident, token, count, *rest = args
        window = self.windows[ident]
        assert window["token"] == token and window["count"] == count
        idle = lambda slot: f"about:blank#bloom-slot-{token}-{slot}"
        if action == "init":
            window["slots"] = {
                n: {"url": idle(n), "stamp": "", "ready": "complete"} for n in range(1, count + 1)
            }
            return "initialized"
        if action == "close":
            if any(s["url"] != idle(n) for n, s in window["slots"].items()):
                raise RuntimeError("active or modified content")
            del self.windows[ident]
            return "quit" if rest == ["quit-if-last"] and not self.windows else "closed"
        if action == "resize":
            window["width"], window["height"] = rest
            if self.maximum_height:
                window["height"] = min(window["height"], self.maximum_height)
            return "resized"
        slot, *rest = rest
        state = window["slots"][slot]
        if action == "state":
            return (
                state["url"]
                + "\n"
                + json.dumps(
                    {
                        **state,
                        "outerWidth": window["width"],
                        "outerHeight": window["height"],
                        "width": window["width"],
                        "height": window["height"] - 52,
                        "dpr": 1,
                        "page_height": 5000,
                        "scroll_y": 0,
                    }
                )
            )
        if action == "navigate":
            before, url = rest
            assert state["url"] == before
            state.update(url=url, stamp="")
        elif action == "claim":
            url, stamp = rest
            assert state["url"] == url
            assert not state["stamp"] or state["stamp"] == stamp
            state["stamp"] = stamp
        elif action == "reset":
            stamp, before, requested = rest
            if state["stamp"] not in ("", stamp):
                raise RuntimeError("Tab lease changed")
            if state["stamp"] != stamp and state["url"] not in (before, requested):
                raise RuntimeError("Tab URL changed")
            state.update(url=idle(slot), stamp="")
        elif action == "select":
            assert state["stamp"] == rest[0]
            window["selected"] = slot
        else:
            raise AssertionError(action)
        return action


class Page(TabPage):
    async def metrics(self):
        return await self.state()


@pytest.mark.parametrize("windows", [2, 6])
async def test_tab_pool_reuses_fixed_slots_and_closes_then_quits(tmp_path, windows):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=windows, helper=helper)
    pages = [Page(pool, f"page-{n}", {"settle_seconds": 0}) for n in range(6)]
    await asyncio.gather(*(p.__aenter__() for p in pages))
    assert len(helper.windows) == windows and len(pool.active) == 6
    assert len({(p.window, p.slot) for p in pages}) == 6
    # Duplicate URLs remain separate leases; neither content nor URL is an ID.
    await asyncio.gather(*(p.navigate("https://example.test/same") for p in pages))
    tokens = {p.tab_token for p in pages}
    assert len(tokens) == 6
    await asyncio.gather(*(p.__aexit__() for p in pages))
    async with Page(pool, "reuse") as page:
        assert page.tab_token not in tokens
        assert page.last_url.startswith("about:blank#bloom-slot-")
    await pool.close()
    assert not helper.windows and pool.lifetime is None
    assert helper.calls[-1][0] == "close" and helper.calls[-1][1][-1] == "quit-if-last"
    assert json.loads((pool.directory / "pool.json").read_text())["application"] == "quit"


async def test_cancel_accepted_pool_open_records_identity_and_cleans(tmp_path):
    helper = Native(tmp_path)
    helper.open_ack = asyncio.Event()
    pool = TabPool(tmp_path, windows=1, tabs=2, helper=helper)
    task = asyncio.create_task(pool.start())
    await helper.opened.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    helper.open_ack.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not helper.windows and pool.closed and pool.lifetime is None


@pytest.mark.parametrize("change", ["stamp", "url"])
async def test_modified_slot_preserved_and_new_work_fails_without_hanging(tmp_path, change):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = await Page(pool, "changed").__aenter__()
    state = helper.windows[page.window]["slots"][page.slot]
    state[change] = "foreign-lease" if change == "stamp" else "https://user.test/"
    with pytest.raises(RuntimeError, match="Tab .* changed"):
        await page.__aexit__()
    with pytest.raises(RuntimeError, match="ownership changed"):
        await Page(pool, "later").__aenter__()
    # A stamped foreign document at an unchanged URL must also remain preserved.
    state["url"] = "https://user.test/"
    with pytest.raises(RuntimeError, match="cleanup needs review"):
        await pool.close()
    assert helper.windows and pool.lifetime is None
    assert "quit-if-empty" not in [c[0] for c in helper.calls]


@pytest.mark.parametrize("windows,pages_count", [(2, 4), (None, 6)])
async def test_capture_mutex_is_per_window_not_per_pool(tmp_path, windows, pages_count):
    helper = Native(tmp_path)
    pool = TabPool(
        tmp_path, helper=helper, **({"windows": windows, "tabs": pages_count} if windows else {})
    )
    capture_lanes = windows or 6
    entered = []
    release = asyncio.Event()

    class Capture(Page):
        async def evaluate(self, mode, **options):
            assert mode == "extract"
            return {"text": "background DOM", "url": self.last_url, "status": "ok"}

        async def _capture(self, *args, **kwargs):
            assert kwargs["page"]["text"] == "background DOM"
            entered.append((self.window, self.slot))
            await release.wait()
            assert helper.windows[self.window]["selected"] == self.slot
            return {}

    pages = [
        await Capture(pool, f"capture-{n}", {"settle_seconds": 0}).__aenter__()
        for n in range(pages_count)
    ]
    await asyncio.gather(*(p.navigate("https://example.test/page") for p in pages))
    tasks = [asyncio.create_task(p.capture("https://example.test/page", tmp_path)) for p in pages]
    async with asyncio.timeout(3):
        while len(entered) < capture_lanes:
            await asyncio.sleep(0.01)
    assert len({w for w, _ in entered}) == capture_lanes
    await asyncio.sleep(0.05)
    assert len(entered) == capture_lanes
    release.set()
    await asyncio.gather(*tasks)
    assert len(entered) == pages_count
    await asyncio.gather(*(p.__aexit__() for p in pages))
    await pool.close()


async def test_cancel_before_commit_resets_requested_page_and_releases_slot(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = Page(pool, "cancel")

    async def operation():
        async with page:
            await page.navigate("https://example.test/slow")

    task = asyncio.create_task(operation())
    async with asyncio.timeout(3):
        while not any(c[0] == "navigate" for c in helper.calls):
            await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not pool.active and pool.available.qsize() == 1
    await pool.close()


async def test_other_browser_client_prevents_application_quit(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, helper=helper, windows=1, tabs=1)
    await pool.start()
    async with lease(tmp_path / "web/safari.lock", fcntl.LOCK_SH):
        await pool.close()
    assert helper.calls[-1][0] == "close" and helper.calls[-1][1][-1] == "close"
    assert (
        json.loads((pool.directory / "pool.json").read_text())["application"]
        == "preserved_other_client"
    )


async def test_unrelated_window_prevents_quit_even_with_exclusive_lease(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, helper=helper, windows=1, tabs=1)
    await pool.start()
    sentinel = {"user": "untouched"}
    helper.windows[99] = sentinel
    await pool.close()
    assert helper.windows == {99: sentinel}
    assert json.loads((pool.directory / "pool.json").read_text())["application"] == "preserved"


async def test_background_navigation_does_not_wait_for_another_tabs_capture(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=2, helper=helper)
    first, second = [await Page(pool, str(i), {"settle_seconds": 0}).__aenter__() for i in range(2)]
    try:
        async with first.pool_window.lock:
            await asyncio.wait_for(second.navigate("https://example.test/background"), 2)
            assert second.claimed and second.last_url.endswith("/background")
            assert "selected" not in helper.windows[first.window]
            await asyncio.wait_for(second.__aexit__(), 2)
            assert second.tab_token not in pool.active
    finally:
        await asyncio.gather(first.__aexit__(), second.__aexit__())
        await pool.close()


async def test_final_text_refresh_releases_capture_mutex(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=2, helper=helper)
    second_capture = asyncio.Event()

    class Capture(Page):
        extracts = 0

        async def evaluate(self, mode, **options):
            assert mode == "extract"
            self.extracts += 1
            if self.operation == "first" and self.extracts == 2:
                assert not self.capturing
                await second_capture.wait()
            return {"text": "complete refreshed DOM", "url": self.last_url, "status": "ok"}

        async def _capture(self, *args, **kwargs):
            if self.operation == "second":
                second_capture.set()
            return {"status": "ok", "images": [{"native": True}], "capture_coverage": []}

    pages = [
        await Capture(pool, name, {"settle_seconds": 0}).__aenter__()
        for name in ("first", "second")
    ]
    try:
        results = await asyncio.wait_for(
            asyncio.gather(
                *(p.capture("https://example.test/" + p.operation, tmp_path) for p in pages)
            ),
            3,
        )
        assert all(r["text"] == "complete refreshed DOM" and r["images"] for r in results)
    finally:
        await asyncio.gather(*(p.__aexit__() for p in pages))
        await pool.close()


@pytest.mark.parametrize("external_resize", [False, True])
async def test_clamped_viewport_is_reused_only_while_actual_geometry_stays_equal(
    tmp_path, external_resize
):
    helper = Native(tmp_path)
    helper.maximum_height = 979
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)

    class Capture(Page):
        async def evaluate(self, mode, **options):
            return {"url": self.last_url, "status": "ok", "text": "Full source"}

        async def _capture(self, *args, **kwargs):
            return {"status": "ok", "images": [], "capture_coverage": []}

    try:
        for index in range(2):
            async with Capture(pool, str(index), {"settle_seconds": 0}) as page:
                if index and external_resize:
                    helper.windows[page.window]["height"] = 900
                await page.capture("https://example.test/" + str(index), tmp_path)
        assert len([c for c in helper.calls if c[0] == "resize"]) == (2 if external_resize else 1)
    finally:
        await pool.close()
