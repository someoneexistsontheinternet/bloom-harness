import asyncio
import json
from pathlib import Path
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom_safari.safari import Safari
from bloom_safari.service import BrowserService
from test_models_context import Scripted
from test_safari_parallel import wait_for
from test_search_flow import Pages, until


async def test_worker_cancel_drains_six_windows_and_queue_without_stopping_other_job(tmp_path):
    active, started, closed = set(), [], []
    release = asyncio.Event()

    class Browser(Pages):
        def __init__(self, workspace, operation):
            self.operation = operation

        async def __aenter__(self):
            active.add(self.operation)
            assert len(active) <= 6
            return self

        async def __aexit__(self, *_):
            active.remove(self.operation)
            closed.append(self.operation)

        async def capture(self, url, destination, **geometry):
            started.append(url)
            await release.wait()
            return await super().capture(url, destination, **geometry)

    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    service = BrowserService(loop.store, Browser)
    loop.services["safari"] = service
    folder = loop.agents.path("astra") / "tools"
    (folder / "nested.py").write_text('''async def run(tool, urls: list[str]):
    """Run a nested browser operation."""
    return await tool.invoke("child", {"urls": urls})
''')
    (folder / "child.py").write_text('''async def run(tool, urls: list[str]):
    """Capture pages through the broker."""
    return await tool.service("safari", urls=urls)
''')
    await loop.jobs.start()
    try:
        urls = [f"https://example.test/cancel/{n}" for n in range(8)]
        root = loop.jobs.submit(Actor("astra"), "nested", {"urls": urls})
        await until(loop, lambda: len(active) == 6 and len(service.pages.waiting) == 2)
        other_url = "https://example.test/other"
        other = loop.jobs.submit(Actor("astra"), "nested", {"urls": [other_url]})
        await until(loop, lambda: len(service.pages.waiting) == 3)
        assert (await loop.jobs.cancel(root["id"]))["status"] == "cancelled"
        await wait_for(lambda: other_url in started)
        assert started[:6] == urls[:6]
        assert len(started) == 7 and len(closed) == 6
        assert not service.pages.waiting and len(active) == 1
        children = [j for j in loop.jobs.states() if j.get("parent") == root["id"]]
        assert len(children) == 1 and children[0]["status"] == "cancelled"
        receipts = loop.store.events("service.completed")
        assert len(receipts) == 1
        cancelled = loop.store.json(receipts[0]["data"]["result"])
        assert cancelled["status"] == "cancelled" and not cancelled["capture_complete"]
        release.set()
        await until(loop, lambda: loop.jobs.get(other["id"])["status"] == "completed")
        assert not active and not service.operations and not service.inflight
        assert not loop.jobs.unsettled_effects(root["id"])
        assert not loop.store.events("model.started")
    finally:
        release.set()
        await loop.jobs.close()
        loop.store.close()


async def test_cancel_during_accepted_window_open_recovers_id_and_closes(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()
    closed = []

    class Browser(Safari):
        async def bridge(self, action, *args):
            if action == "open":
                entered.set()
                await release.wait()
                return "17"
            if action == "url":
                return "about:blank"
            assert action == "close" and self.window == 17
            closed.append(args)
            return ""

    browser = Browser(tmp_path, "opening")
    task = asyncio.create_task(browser.__aenter__())
    await entered.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed == [("about:blank",)]
    assert json.loads((browser.directory / "browser.json").read_text())["status"] == "closed"
    assert browser.lock is None


@pytest.mark.parametrize("phase", ["navigation", "closing"])
async def test_cancel_during_navigation_or_cleanup_closes_owned_window(tmp_path, phase):
    entered, release = asyncio.Event(), asyncio.Event()
    closed = []

    class Browser(Safari):
        current_url = "about:blank"
        closing = False

        async def bridge(self, action, *args):
            if action == "open":
                return "23"
            if action == "url":
                if self.closing and phase == "closing":
                    entered.set()
                    await release.wait()
                return self.current_url
            if action == "navigate":
                self.current_url = args[0]
                entered.set()
                await release.wait()
                return ""
            assert action == "close" and args == (self.current_url,)
            closed.append(self.window)
            return ""

        async def metrics(self):
            return {}

        async def image_helper(self):
            return Path("fixture-image-helper")

        async def close_window(self):
            self.closing = True
            await super().close_window()

    browser = Browser(tmp_path, phase)

    async def operation():
        async with browser:
            if phase == "navigation":
                await browser.navigate("https://example.test/owned")

    task = asyncio.create_task(operation())
    await entered.wait()
    task.cancel()
    if phase == "closing":
        await asyncio.sleep(0)
        assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed == [23]
    assert json.loads((browser.directory / "browser.json").read_text())["status"] == "closed"
    assert browser.lock is None
