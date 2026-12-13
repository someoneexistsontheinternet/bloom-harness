import asyncio
import fcntl
from pathlib import Path

import pytest

from bloom_safari.safari import Safari, lease
from bloom_safari.pages import PagePool
from bloom_safari.service import BrowserService
from bloom41.agents import Actor, Agents
from bloom41.store import Store
from test_search import Captures
from test_search_flow import Pages


async def test_shared_windows_respect_legacy_exclusive_lease_and_cancel(tmp_path):
    path = tmp_path / "safari.lock"
    async with lease(path, fcntl.LOCK_SH):
        async with lease(path, fcntl.LOCK_SH):
            with pytest.raises(TimeoutError):
                async with lease(path, fcntl.LOCK_EX, timeout=0):
                    pytest.fail("Exclusive legacy capture overlapped new windows")
    async with lease(path, fcntl.LOCK_EX):
        task = asyncio.create_task(lease(path, fcntl.LOCK_SH).__aenter__())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    async with lease(path, fcntl.LOCK_EX, timeout=0):
        pass


async def test_cold_image_helper_build_is_single_and_cancelled_build_retries(tmp_path, monkeypatch):
    import bloom_safari.safari as module

    workspace = tmp_path / "workspace"
    (workspace / "web").mkdir(parents=True)
    builds, entered, release = [], asyncio.Event(), asyncio.Event()

    async def compile(*args, **kwargs):
        builds.append(args)
        entered.set()
        await release.wait()
        Path(args[-1]).write_bytes(b"fixture executable")
        return b"fixture compilation"

    monkeypatch.setattr(module, "command", compile)
    first, second = Safari(workspace, "first"), Safari(workspace, "second")
    cancelled = asyncio.create_task(first.image_helper())
    await entered.wait()
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    release.set()
    results = await asyncio.gather(first.image_helper(), second.image_helper())
    assert len(builds) == 2  # One cancelled compilation, one successful compilation.
    assert results[0] == results[1] and results[0].read_bytes() == b"fixture executable"
    assert not list((workspace / "web/native").glob("*.pending"))


async def test_one_window_serializes_document_operations(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    class Window(Safari):
        async def _capture(self, *args, **kwargs):
            entered.set()
            await release.wait()
            return "captured"

        async def navigate(self, url):
            assert release.is_set(), "Discovery changed a window during capture"

        async def evaluate(self, mode):
            return "discovered"

    browser = Window(tmp_path, "window")
    capture = asyncio.create_task(browser.capture("https://example.test", tmp_path))
    await entered.wait()
    discovery = asyncio.create_task(browser.discover_page("https://example.test/search"))
    await asyncio.sleep(0)
    assert not discovery.done()
    release.set()
    assert await asyncio.gather(capture, discovery) == ["captured", "discovered"]


async def wait_for(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.001)


@pytest.fixture
def browser_store(tmp_path):
    store = Store(tmp_path)
    Agents(store).bootstrap()
    yield store
    store.close()


async def test_page_admission_is_fair_and_cancellation_releases_granted_slot():
    pool = PagePool(1)
    order = []
    release = asyncio.Event()

    async def use(operation, page, direct=False):
        async with pool.slot(operation, page, direct=direct):
            order.append(page)
            await release.wait()

    blocker = asyncio.create_task(use("blocker", "blocker"))
    await wait_for(lambda: order)
    tasks = [asyncio.create_task(use("bulk", f"bulk-{n}")) for n in range(5)]
    tasks += [asyncio.create_task(use("new-search", "new-search"))]
    tasks += [asyncio.create_task(use("direct", f"direct-{n}", True)) for n in range(5)]
    await wait_for(lambda: len(pool.waiting) == 11)
    # Cancelling an admitted-but-not-yet-resumed waiter must release its slot.
    blocker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await blocker
    release.set()
    await asyncio.gather(*tasks)
    assert order[1:4] == ["direct-0", "direct-1", "bulk-0"]
    assert order.index("new-search") < order.index("bulk-2")
    assert pool.active == 0 and not pool.waiting

    # Hit the actual grant/cancel race, before the waiter resumes from ready.
    release.clear()
    async with pool.slot("first", "first"):
        second = asyncio.create_task(use("second", "second"))
        await wait_for(lambda: "second" in pool.waiting)
    assert pool.active == 1 and not pool.waiting
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    assert pool.active == 0 and not pool.waiting


async def test_twenty_pages_overlap_and_late_direct_read_overtakes_batch(browser_store):
    starts, gates, operations, emitted = [], {}, [], []
    active = peak = 0

    class Browser(Captures):
        async def __aenter__(self):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            operations.append(self.operation)
            return self

        async def __aexit__(self, *_):
            nonlocal active
            active -= 1

        async def capture(self, url, destination, **geometry):
            starts.append(url)
            await gates.setdefault(url, asyncio.Event()).wait()
            return await Pages.capture(self, url, destination, **geometry)

    service = BrowserService(browser_store, Browser, window_limit=3)

    async def emit(packet):
        emitted.append(packet)

    batch = asyncio.create_task(
        service(Actor("astra"), {"id": "batch"}, {"query": "bulk", "max_sources": 20}, emit=emit)
    )
    await wait_for(lambda: len(starts) == 3 and len(service.pages.waiting) == 17)
    direct_url = "https://target.test/urgent"
    direct = asyncio.create_task(service(Actor("astra"), {"id": "direct"}, {"urls": [direct_url]}))
    await wait_for(lambda: len(service.pages.waiting) == 18)
    gates[starts[2]].set()
    await wait_for(lambda: direct_url in starts)
    assert starts[3] == direct_url and not batch.done()
    first_source = next(p for p in emitted if p["kind"] == "source")
    assert first_source["source"]["rank"] == 3 and first_source["source_count"] == 20
    assert any(p["kind"] == "candidates" and len(p["candidates"]) == 20 for p in emitted)
    gates[direct_url].set()
    assert (await direct)["capture_complete"]
    while not batch.done():
        for gate in list(gates.values()):
            gate.set()
        await asyncio.sleep(0.001)
    result = await batch
    assert result["capture_complete"] and result["discovery_complete"]
    assert [s["rank"] for s in result["sources"]] == list(range(1, 21))
    assert len(operations) == len(set(operations)) == 23  # Two discovery pages + 21 sources.
    assert active == 0 and peak == 3
    queued = browser_store.events("web.page_queued")
    finished = browser_store.events("web.page_finished")
    assert len(queued) == len(finished) == 23
    assert all(e["data"]["status"] == "completed" for e in finished)
    assert not service.pages.waiting and not service.pages.last_served and not service.inflight


async def test_direct_join_promotes_queued_source_without_duplicate_capture(browser_store):
    starts, gates = [], {}

    class Browser(Captures):
        async def capture(self, url, destination, **geometry):
            starts.append(url)
            await gates.setdefault(url, asyncio.Event()).wait()
            return await Pages.capture(self, url, destination, **geometry)

    service = BrowserService(browser_store, Browser, window_limit=1)
    batch = asyncio.create_task(
        service(Actor("astra"), {"id": "batch"}, {"query": "bulk", "max_sources": 20})
    )
    await wait_for(lambda: len(service.pages.waiting) == 19)
    url = "https://example.test/page/19"
    joined = asyncio.create_task(service(Actor("astra"), {"id": "join"}, {"urls": [url]}))
    await wait_for(lambda: browser_store.events("web.page_promoted"))
    while url not in starts:
        for gate in list(gates.values()):
            gate.set()
        await asyncio.sleep(0.001)
    assert starts.index(url) <= 2  # Periodic oldest page may take one turn first.
    gates[url].set()
    result = await joined
    assert result["reused_sources"] == 1
    assert result["sources"][0]["reused_from"]["mode"] == "in_flight"
    while not batch.done():
        for gate in list(gates.values()):
            gate.set()
        await asyncio.sleep(0.001)
    assert (await batch)["capture_complete"]
    assert starts.count(url) == 1 and len(starts) == 20


async def test_cancelled_batch_settles_joiners_and_leaves_no_windows_or_replay(browser_store):
    starts, closed = [], []
    release = asyncio.Event()

    class Browser(Pages):
        def __init__(self, workspace, operation):
            self.operation = operation

        async def __aexit__(self, *_):
            closed.append(self.operation)

        async def capture(self, url, destination, **geometry):
            starts.append(url)
            await release.wait()
            return await super().capture(url, destination, **geometry)

    service = BrowserService(browser_store, Browser, window_limit=1)
    args = {"urls": ["https://example.test/1", "https://example.test/2"]}
    batch = asyncio.create_task(service(Actor("astra"), {"id": "cancel"}, args))
    await wait_for(lambda: len(service.pages.waiting) == 1)
    joined = asyncio.create_task(
        service(Actor("astra"), {"id": "join"}, {"urls": args["urls"][1:]})
    )
    await wait_for(lambda: browser_store.events("web.page_promoted"))
    batch.cancel()
    with pytest.raises(asyncio.CancelledError):
        await batch
    result = await joined
    assert result["status"] == "capture_failed" and "no automatic replay" in result["error"]
    assert len(starts) == len(closed) == 1
    assert service.pages.active == 0 and not service.pages.waiting and not service.inflight
    assert all(
        e["data"]["status"] == "cancelled" for e in browser_store.events("web.page_finished")
    )
    with pytest.raises(RuntimeError, match="Unsettled Safari"):
        await service(Actor("astra"), {"id": "cancel"}, args)
    release.set()
    fresh = await service(Actor("astra"), {"id": "new-explicit-intent"}, args)
    assert fresh["capture_complete"] and len(starts) == 3


async def test_cancelling_joiner_preserves_active_capture(browser_store):
    entered, release = asyncio.Event(), asyncio.Event()

    class Browser(Pages):
        async def capture(self, *args, **kwargs):
            entered.set()
            await release.wait()
            return await super().capture(*args, **kwargs)

    service = BrowserService(browser_store, Browser)
    args = {"urls": ["https://example.test/1"]}
    source = asyncio.create_task(service(Actor("astra"), {"id": "source"}, args))
    await entered.wait()
    joined = asyncio.create_task(service(Actor("astra"), {"id": "join"}, args))
    await asyncio.sleep(0.01)
    joined.cancel()
    with pytest.raises(asyncio.CancelledError):
        await joined
    assert not source.done() and not next(iter(service.inflight.values()))["result"].cancelled()
    release.set()
    result = await source
    assert result["capture_complete"]
    replay = await service(Actor("astra"), {"id": "source"}, args)
    assert replay == result and len(browser_store.events("web.page_queued")) == 1
