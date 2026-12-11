import sys

import pytest

from bloom41.agents import Actor, Agents
from bloom41.loop import Loop
from bloom41.store import Store
from bloom_safari.service import BrowserService
from test_delivery import done
from test_models_context import Scripted
from test_search import Captures
from test_search_flow import Pages, read_reply


@pytest.mark.parametrize("limit", [None, 1, 3, 20])
async def test_discovery_respects_default_and_explicit_ceiling(tmp_path, limit):
    store = Store(tmp_path)
    Agents(store).bootstrap()
    try:
        args = {"query": "fixture"}
        if limit is not None:
            args["max_sources"] = limit
        service = BrowserService(store, Captures)
        result = await service(Actor("astra"), {"id": "search"}, args)
        assert len(result["sources"]) == (limit or 5)
        assert result["candidate_limit"] == (limit or 5)
        assert result["discovery_complete"] and result["limit_reached"]
        assert result["capture_complete"]
        assert await service(Actor("astra"), {"id": "search"}, args) == result
        assert len(store.events("web.started")) == 1
    finally:
        store.close()


async def test_short_discovery_is_valid_and_does_not_pad_or_buy_extra_readers(tmp_path):
    class Browser(Pages):
        discoveries = 0

        async def discover_page(self, url):
            self.discoveries += 1
            assert self.discoveries == 1
            return {
                "url": url,
                "results": [
                    {"url": "https://example.test/one", "title": "One relevant primary source"}
                ],
            }

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            return read_reply(request)

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.models.grant(1)
    loop.services["safari"] = BrowserService(loop.store, Browser)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(Actor("astra"), "search", {"query": "single missing fact"})
        completed = await done(loop.jobs, job["id"])
        assert completed["status"] == "completed"
        result = loop.store.json(completed["result"])
        assert result["status"] == "completed" and len(result["selected"]) == 1
        assert result["candidate_count"] == 1 and result["discovery_complete"]
        assert not result["limit_reached"] and result["discovery_limitation"] is None
        assert not any("Only" in text or "padding" in text for text in result["limitations"])
        assert len(provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_explicit_urls_are_not_silently_reduced_to_discovery_limit(tmp_path):
    store = Store(tmp_path)
    Agents(store).bootstrap()
    try:
        result = await BrowserService(store, Pages)(
            Actor("astra"),
            {"id": "urls"},
            {"urls": [f"https://example.test/{i}" for i in range(8)], "max_sources": 1},
        )
        assert len(result["sources"]) == 8 and result["capture_complete"]
        assert result["candidate_limit"] == 8
    finally:
        store.close()


@pytest.mark.parametrize("limit", [0, 21, -1, True, 1.5, "5"])
async def test_invalid_limit_has_no_browser_effects(tmp_path, limit):
    store = Store(tmp_path)
    Agents(store).bootstrap()
    try:
        with pytest.raises(ValueError, match="max_sources"):
            await BrowserService(store, Captures)(
                Actor("astra"), {"id": "invalid"}, {"query": "fixture", "max_sources": limit}
            )
        assert not store.events("web.started")
    finally:
        store.close()
