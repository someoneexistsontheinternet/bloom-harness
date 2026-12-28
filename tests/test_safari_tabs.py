import asyncio
import fcntl
import json

import pytest

from bloom_safari.tabs import TabPage, TabPool, navigation_url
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


@pytest.mark.parametrize(
    "source,expected",
    [
        ("https://example.test", "https://example.test/"),
        ("https://example.test?q=a%2Fb#x", "https://example.test/?q=a%2Fb#x"),
        ("http://example.test:8080", "http://example.test:8080/"),
        ("https://example.test/path?a=2&a=1", "https://example.test/path?a=2&a=1"),
        ("about:blank#owned", "about:blank#owned"),
    ],
)
def test_navigation_normalization_changes_only_an_empty_http_path(source, expected):
    assert navigation_url(source) == expected


async def test_native_error_page_with_normalized_root_url_releases_its_slot(tmp_path):
    class ErrorPage(Native):
        async def call(self, action, *args):
            result = await super().call(action, *args)
            if action == "navigate":
                self.windows[args[0]]["slots"][args[3]]["url"] = args[-1] + "/"
            elif action == "state":
                native, raw = result.split("\n", 1)
                state = json.loads(raw)
                if native.startswith("https://"):
                    state["url"] = "safari-resource:/ErrorPage.html"
                return native + "\n" + json.dumps(state)
            return result

    helper = ErrorPage(tmp_path)
    events = []
    pool = TabPool(
        tmp_path,
        windows=1,
        tabs=1,
        helper=helper,
        event=lambda kind, data: events.append((kind, data)),
    )
    page = await Page(pool, "failed-root", {"page_timeout_seconds": 2}).__aenter__()
    with pytest.raises(RuntimeError, match="browser error page"):
        await page.navigate("https://example.test")
    await page.__aexit__()
    assert not pool.broken and pool.available.qsize() == 1
    assert [name for name, _ in events].count("web.page_reset_recovered") == 1
    assert len([c for c in helper.calls if c[0] == "reset"]) == 2
    async with Page(pool, "reuse"):
        pass
    await pool.close()
    assert not helper.windows


async def test_one_bad_window_does_not_disable_the_surviving_capture_lane(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=2, tabs=2, helper=helper)
    bad = await Page(pool, "bad").__aenter__()
    good = await Page(pool, "good").__aenter__()
    bad_id = bad.window
    helper.windows[bad_id]["slots"][bad.slot]["url"] = "https://user.test/changed"
    with pytest.raises(RuntimeError, match="Tab URL changed"):
        await bad.__aexit__()
    assert not pool.broken
    queued = Page(pool, "queued")
    waiting = asyncio.create_task(queued.__aenter__())
    await asyncio.sleep(0)
    assert not waiting.done()
    await good.__aexit__()
    async with asyncio.timeout(2):
        await waiting
    assert queued.window == good.window
    await queued.__aexit__()
    with pytest.raises(RuntimeError, match="cleanup needs review"):
        await pool.close()
    assert set(helper.windows) == {bad_id}
    assert helper.windows[bad_id]["slots"][1]["url"] == "https://user.test/changed"


async def test_waiters_wake_when_the_last_usable_window_is_quarantined(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=2, tabs=2, helper=helper)
    pages = [await Page(pool, str(n)).__aenter__() for n in range(2)]
    waiting = asyncio.create_task(Page(pool, "waiting").__aenter__())
    await asyncio.sleep(0)
    for page in pages:
        helper.windows[page.window]["slots"][page.slot]["stamp"] = "foreign"
        with pytest.raises(RuntimeError, match="Tab lease changed"):
            await page.__aexit__()
    async with asyncio.timeout(2):
        with pytest.raises(RuntimeError, match="ownership changed"):
            await waiting
    assert pool.broken and not pool.active
    with pytest.raises(RuntimeError, match="cleanup needs review"):
        await pool.close()


async def test_cancelling_capacity_wait_does_not_leak_a_lease(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = await Page(pool, "active").__aenter__()
    waiting = asyncio.create_task(Page(pool, "waiting").__aenter__())
    await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert len(pool.active) == 1
    await page.__aexit__()
    assert pool.available.qsize() == 1 and not pool.active
    await pool.close()


async def test_service_journal_distinguishes_several_window_failures(tmp_path):
    from bloom41.store import Store
    from bloom_safari.tab_service import TabBrowserService

    store = Store(tmp_path / "run")
    helper = Native(tmp_path / "browser")
    service = TabBrowserService(
        store, browser_workspace=tmp_path / "browser", window_limit=2, tab_limit=2, helper=helper
    )
    try:
        pages = [await Page(service.pool, str(n)).__aenter__() for n in range(2)]
        for page in pages:
            helper.windows[page.window]["slots"][page.slot]["url"] = "https://user.test/"
            with pytest.raises(RuntimeError, match="Tab URL changed"):
                await page.__aexit__()
        assert len(store.events("web.pool_degraded")) == 2
        with pytest.raises(RuntimeError, match="cleanup needs review"):
            await service.close()
        assert len(store.events("web.pool_closed")) == 1
    finally:
        store.close()


@pytest.mark.parametrize(
    "error", ["Tab navigated before ownership was recorded", "Tab document has not committed"]
)
async def test_initial_navigation_rechecks_a_rejected_claim_without_renavigating(tmp_path, error):
    class Redirect(Native):
        rejected = False

        async def call(self, action, *args):
            if action == "claim" and not self.rejected:
                self.rejected = True
                self.calls.append((action, args))
                self.windows[args[0]]["slots"][args[3]]["url"] = "https://example.test/final"
                raise RuntimeError(error)
            return await super().call(action, *args)

    helper = Redirect(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    async with Page(pool, "redirect", {"settle_seconds": 0, "page_timeout_seconds": 3}) as page:
        await page.navigate("https://example.test/start")
        assert page.last_url == "https://example.test/final" and page.claimed
        assert len([c for c in helper.calls if c[0] == "navigate"]) == 1
        assert len([c for c in helper.calls if c[0] == "claim"]) == 2
    await pool.close()
    assert not helper.windows


@pytest.mark.parametrize("path", ["goto?url=opaque", "url?url=opaque"])
async def test_google_intermediate_is_not_claimed_before_its_redirect(tmp_path, path):
    class Redirect(Native):
        polls = 0

        async def call(self, action, *args):
            if action == "state":
                self.polls += 1
                if self.polls == 3:
                    self.windows[args[0]]["slots"][args[3]]["url"] = "https://publisher.test/page"
            return await super().call(action, *args)

    helper = Redirect(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    async with Page(pool, "google-redirect", {"settle_seconds": 0}) as page:
        await page.navigate("https://www.google.com/" + path)
        assert page.last_url == "https://publisher.test/page"
        claims = [args for action, args in helper.calls if action == "claim"]
        assert len(claims) == 1 and claims[0][-2] == page.last_url
        assert len([c for c in helper.calls if c[0] == "navigate"]) == 1
    await pool.close()
    assert not helper.windows


async def test_settling_follows_redirects_before_marking_the_destination_loaded(tmp_path):
    class Redirect(Native):
        polls = 0

        async def call(self, action, *args):
            if action == "state":
                self.polls += 1
                if self.polls == 2:
                    self.windows[args[0]]["slots"][args[3]]["url"] = "https://publisher.test/final"
            return await super().call(action, *args)

    helper = Redirect(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    async with Page(pool, "settle", {"settle_seconds": 0.4}) as page:
        await page.navigate("https://publisher.test/redirect")
        claims = [args for action, args in helper.calls if action == "claim"]
        assert claims[-1][-2] == "https://publisher.test/final"
        assert page.last["url"] == "https://publisher.test/final"
        assert [action for action, _ in helper.calls].count("navigate") == 1
    await pool.close()


async def test_navigation_retries_only_transient_read_failure_without_new_effect(tmp_path):
    class Committing(Native):
        failed = False

        async def call(self, action, *args):
            if action == "state" and not self.failed:
                self.failed = True
                raise RuntimeError("The variable stateText is not defined. (-2753)")
            return await super().call(action, *args)

    helper = Committing(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    async with Page(pool, "commit", {"settle_seconds": 0}) as page:
        await page.navigate("https://publisher.test/page")
    assert len([c for c in helper.calls if c[0] == "navigate"]) == 1
    await pool.close()


async def test_navigation_never_adopts_a_foreign_lease(tmp_path):
    class Foreign(Native):
        async def call(self, action, *args):
            result = await super().call(action, *args)
            if action == "navigate":
                self.windows[args[0]]["slots"][args[3]]["stamp"] = "foreign"
            return result

    helper = Foreign(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = await Page(pool, "foreign", {"settle_seconds": 0}).__aenter__()
    with pytest.raises(RuntimeError, match="Tab lease changed"):
        await page.navigate("https://publisher.test/page")
    assert not [c for c in helper.calls if c[0] == "claim"]
    with pytest.raises(RuntimeError, match="Tab lease changed"):
        await page.__aexit__()
    with pytest.raises(RuntimeError, match="cleanup needs review"):
        await pool.close()
    assert helper.windows


async def test_google_redirect_timeout_remains_bounded_and_releases_original_url(tmp_path):
    helper = Native(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    async with Page(pool, "timeout", {"page_timeout_seconds": 0.8}) as page:
        with pytest.raises(TimeoutError):
            await page.navigate("https://www.google.com/goto?url=opaque")
    assert not [c for c in helper.calls if c[0] == "claim"]
    await pool.close()
    assert not helper.windows


async def test_cancelled_rejected_claim_does_not_restart_navigation(tmp_path):
    entered, finish = asyncio.Event(), asyncio.Event()

    class DelayedFailure(Native):
        async def call(self, action, *args):
            if action == "claim":
                self.calls.append((action, args))
                entered.set()
                await finish.wait()
                raise RuntimeError("Tab document has not committed")
            return await super().call(action, *args)

    helper = DelayedFailure(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)

    async def capture():
        async with Page(pool, "cancel-claim") as page:
            await page.navigate("https://example.test/start")

    task = asyncio.create_task(capture())
    await entered.wait()
    task.cancel()
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len([c for c in helper.calls if c[0] == "claim"]) == 1
    assert not pool.active
    await pool.close()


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


async def test_loading_redirect_is_owned_before_timeout_and_releases_without_replay(tmp_path):
    class SlowDestination(Native):
        async def call(self, action, *args):
            result = await super().call(action, *args)
            if action == "navigate":
                self.windows[args[0]]["slots"][args[3]].update(
                    url="https://example.test/redirected", ready="loading"
                )
            return result

    helper = SlowDestination(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = await Page(pool, "slow-redirect", {"page_timeout_seconds": 0.7}).__aenter__()
    with pytest.raises(TimeoutError):
        await page.navigate("https://www.google.com/goto?url=opaque")
    assert page.claimed and page.last_url == "https://example.test/redirected"
    assert page.loaded_request is None  # Ownership is not successful capture.
    await page.__aexit__()
    await pool.close()
    assert not helper.windows
    assert [c[0] for c in helper.calls].count("navigate") == 1


async def test_cancelled_inflight_state_retains_late_claim_for_owned_cleanup(tmp_path):
    class LateState(Native):
        entered = asyncio.Event()
        release_read = asyncio.Event()

        async def call(self, action, *args):
            if action == "state" and self.windows[args[0]]["slots"][args[3]]["url"].startswith(
                "https:"
            ):
                self.entered.set()
                await self.release_read.wait()
            result = await super().call(action, *args)
            if action == "navigate":
                self.windows[args[0]]["slots"][args[3]]["url"] = "https://example.test/final"
            return result

    helper = LateState(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = await Page(pool, "late-read").__aenter__()
    task = asyncio.create_task(page.navigate("https://www.google.com/url?q=opaque"))
    await helper.entered.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    helper.release_read.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert page.claimed
    await page.__aexit__()
    await pool.close()
    assert not helper.windows
    assert [c[0] for c in helper.calls].count("navigate") == 1


async def test_user_navigation_after_early_claim_is_still_preserved(tmp_path):
    class Loading(Native):
        async def call(self, action, *args):
            result = await super().call(action, *args)
            if action == "navigate":
                self.windows[args[0]]["slots"][args[3]].update(
                    url="https://example.test/owned", ready="loading"
                )
            return result

    helper = Loading(tmp_path)
    pool = TabPool(tmp_path, windows=1, tabs=1, helper=helper)
    page = await Page(pool, "foreign-after-timeout", {"page_timeout_seconds": 0.7}).__aenter__()
    with pytest.raises(TimeoutError):
        await page.navigate("https://www.google.com/goto?url=opaque")
    helper.windows[page.window]["slots"][page.slot].update(url="https://user.test/new", stamp="")
    with pytest.raises(RuntimeError, match="Tab URL changed"):
        await page.__aexit__()
    with pytest.raises(RuntimeError, match="cleanup needs review"):
        await pool.close()
    assert helper.windows
