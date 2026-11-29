import asyncio
import fcntl
from pathlib import Path

import pytest

from bloom_safari.safari import Safari, lease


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
