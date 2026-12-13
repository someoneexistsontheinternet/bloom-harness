import asyncio

import pytest

from bloom41.agents import Actor, Agents
from bloom41.store import Store, digest, encoded
from bloom_safari.pages import PagePool, PageBudgetExpired
from bloom_safari.service import BrowserService
from test_search_flow import Pages
from test_safari_parallel import wait_for


async def test_page_budget_is_checked_at_admission_not_just_enqueue():
    clock = [0.0]
    pool = PagePool(1, clock=lambda: clock[0])
    opened = []

    async def queued():
        async with pool.slot("later", "later", deadline=100, required_seconds=90):
            opened.append("must not open")

    async with pool.slot("first", "first"):
        task = asyncio.create_task(queued())
        await wait_for(lambda: "later" in pool.waiting)
        clock[0] = 20
    with pytest.raises(PageBudgetExpired, match="not started"):
        await task
    assert not opened and pool.active == 0 and not pool.waiting


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path)
    agents = Agents(store)
    agents.bootstrap()
    agents.create("sol-peer", "sol", "Separate owner", principal=Actor("astra"))
    yield store
    store.close()


async def test_owned_queue_controls_cancel_one_page_and_replay_without_effects(store):
    release, entered = asyncio.Event(), []

    class Browser(Pages):
        async def capture(self, url, destination, **geometry):
            entered.append(url)
            await release.wait()
            return await super().capture(url, destination, **geometry)

    service = BrowserService(store, Browser, window_limit=1)
    args = {"urls": [f"https://example.test/{n}" for n in range(3)]}
    task = asyncio.create_task(service(Actor("astra"), {"id": "capture"}, args))
    try:
        await wait_for(lambda: len(service.pages.waiting) == 2)
        listing = await service(Actor("astra"), {"id": "inspect"}, {"control": "list"})
        assert len(listing["pages"]) == 3
        assert (await service(Actor("sol-peer"), {"id": "foreign-list"}, {"control": "list"}))[
            "pages"
        ] == []
        page_ids = list(service.pages.waiting)
        with pytest.raises(PermissionError):
            await service(
                Actor("sol-peer"), {"id": "foreign"}, {"control": "cancel", "pages": page_ids}
            )
        with pytest.raises(PermissionError):
            await service(
                Actor("astra"),
                {"id": "mixed"},
                {"control": "cancel", "pages": [page_ids[0], "foreign-page"]},
            )
        assert len(service.pages.waiting) == 2
        interrupted = {"control": "cancel", "pages": page_ids[:1]}
        key = "web-page-control:" + digest(encoded(["interrupted", interrupted]))
        store.event("web.page_control_requested", "astra", {"accepted": True}, key=key)
        with pytest.raises(RuntimeError, match="Unsettled"):
            await service(Actor("astra"), {"id": "interrupted"}, interrupted)
        assert len(service.pages.waiting) == 2
        promoted = await service(
            Actor("astra"), {"id": "promote"}, {"control": "promote", "pages": page_ids[:1]}
        )
        assert promoted["pages"][0]["status"] == "promoted"
        control = {"control": "cancel", "pages": page_ids[1:]}
        result = await service(Actor("astra"), {"id": "cancel"}, control)
        assert result["pages"][0]["status"] == "cancelled"
        release.set()
        capture = await task
        assert len(entered) == 2 and not capture["capture_complete"]
        assert any(s["status"] == "capture_cancelled" for s in capture["sources"])
        before = len(store.events("web.page_control_requested"))
        replay = await BrowserService(store, Browser)(Actor("astra"), {"id": "cancel"}, control)
        assert replay == result and len(store.events("web.page_control_requested")) == before
        assert not service.pages.waiting and service.pages.active == 0
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)


async def test_queue_cancel_preserves_other_request_join_and_running_page(store):
    release = asyncio.Event()

    class Browser(Pages):
        async def capture(self, *args, **kwargs):
            await release.wait()
            return await super().capture(*args, **kwargs)

    service = BrowserService(store, Browser, window_limit=1)
    urls = ["https://example.test/first", "https://example.test/shared"]
    task = asyncio.create_task(service(Actor("astra"), {"id": "first"}, {"urls": urls}))
    joined = None
    try:
        await wait_for(lambda: len(service.pages.waiting) == 1)
        page = next(iter(service.pages.waiting))
        joined = asyncio.create_task(service(Actor("astra"), {"id": "join"}, {"urls": urls[1:]}))
        await wait_for(lambda: any(s.get("joiners") for s in service.inflight.values()))
        result = await service(
            Actor("astra"), {"id": "cancel-shared"}, {"control": "cancel", "pages": [page]}
        )
        assert result["pages"][0]["status"] == "shared_capture_preserved"
        running = next(p for p, d in service.page_info.items() if d["status"] == "running")
        result = await service(
            Actor("astra"), {"id": "cancel-running"}, {"control": "cancel", "pages": [running]}
        )
        assert result["pages"][0]["status"] == "not_queued"
        release.set()
        first, second = await asyncio.gather(task, joined)
        assert first["capture_complete"] and second["reused_sources"] == 1
    finally:
        release.set()
        await asyncio.gather(*[t for t in (task, joined) if t], return_exceptions=True)
