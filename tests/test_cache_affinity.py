import asyncio
import json

import httpx
import pytest

from bloom41.agents import Actor
from bloom41.models import Models, Responses
from bloom41.loop import Loop
from bloom41.store import Store
from test_models_context import reply


async def test_parallel_forks_share_affinity_keep_thread_identity_and_reuse_one_pool(tmp_path):
    captured = []

    async def handle(request):
        await asyncio.sleep(0)
        captured.append((dict(request.headers), json.loads(request.content)))
        return httpx.Response(200, json=reply("ready"))

    provider = Responses(transport=httpx.MockTransport(handle))
    provider.headers = lambda: {"Authorization": "Bearer fixture"}
    store = Store(tmp_path)
    models = Models(store, provider)
    models.grant(4)
    original = {"model": "fixture", "instructions": "Unchanged", "input": []}
    actors = [Actor("sol"), Actor("sol", "one"), Actor("sol", "two"), Actor("other")]
    try:
        await asyncio.gather(*(models.call(a, original, call_id=a.scope) for a in actors))
        by_thread = {h["thread-id"]: (h, b) for h, b in captured}
        routes = [store.by_key("model-started:" + a.scope)["data"]["routing"] for a in actors]
        assert len({r["session_id"] for r in routes[:3]}) == 1
        assert routes[-1]["session_id"] != routes[0]["session_id"]
        assert len(by_thread) == 4 and len(provider._clients) == 1
        for actor, route in zip(actors, routes):
            headers, wire = by_thread[route["thread_id"]]
            assert headers["session-id"] == wire["prompt_cache_key"] == route["cache_key"]
            assert "x-codex-turn-state" not in headers  # No cross-turn routing-token replay.
            assert (
                store.json(store.by_key("model-started:" + actor.scope)["data"]["request"]) == wire
            )
            assert {k: wire[k] for k in original} == original
        await models.call(actors[0], original, call_id="sol")
        assert len(captured) == 4 and "prompt_cache_key" not in original
        with pytest.raises(ValueError, match="identity reused"):
            await models.call(actors[-1], original, call_id="sol")
        client = next(iter(provider._clients.values()))
        await models.aclose()
        assert client.is_closed
        owner_route = routes[0]
    finally:
        await models.aclose()
        store.close()

    store = Store(tmp_path)
    models = Models(store, provider)
    models.grant(1)
    try:
        await models.call(Actor("sol"), original, call_id="after-restart")
        assert store.by_key("model-started:after-restart")["data"]["routing"] == owner_route
    finally:
        await models.aclose()
        store.close()


async def test_enabling_affinity_does_not_rewrite_or_rebuy_legacy_receipts(tmp_path):
    calls = []

    async def handle(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=reply("ready"))

    provider = Responses(transport=httpx.MockTransport(handle), cache_affinity=False)
    provider.headers = lambda: {}
    store = Store(tmp_path)
    models = Models(store, provider)
    models.grant(2)
    request = {"model": "fixture", "input": []}
    try:
        before = await models.call(Actor("sol"), request, call_id="old")
        receipt = store.by_key("model-started:old")
        provider.cache_affinity = True
        assert await models.call(Actor("sol"), request, call_id="old") == before
        assert len(calls) == 1 and store.by_key("model-started:old") == receipt
        assert not store.by_key("model-cache-namespace")
        await models.call(Actor("sol"), request, call_id="new")
        assert "prompt_cache_key" not in calls[0] and "prompt_cache_key" in calls[1]
    finally:
        await models.aclose()
        store.close()


async def test_pools_are_scoped_to_auth_owner_and_openai_does_not_get_codex_headers(tmp_path):
    seen = []

    async def handle(request):
        seen.append(dict(request.headers))
        return httpx.Response(200, json=reply("ready"))

    provider = Responses("openai", transport=httpx.MockTransport(handle))
    provider.headers = lambda: {"Authorization": "Bearer first-fixture"}
    store = Store(tmp_path)
    models = Models(store, provider)
    models.grant(2)
    try:
        await models.call(Actor("sol"), {"input": []}, call_id="a")
        provider.headers = lambda: {"Authorization": "Bearer second-fixture"}
        await models.call(Actor("sol"), {"input": []}, call_id="b")
        assert len(provider._clients) == 2
        assert all("session-id" not in h and "thread-id" not in h for h in seen)
        clients = list(provider._clients.values())
        await models.aclose()
        assert all(c.is_closed for c in clients)
    finally:
        await models.aclose()
        store.close()


async def test_reader_ordinal_comparison_preserves_recorded_affinity(tmp_path, monkeypatch):
    requests = []

    async def handle(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=reply("Saved reading"))

    provider = Responses(transport=httpx.MockTransport(handle))
    provider.headers = lambda: {}
    loop = Loop(tmp_path, provider)
    loop.models.grant(1)
    actor = Actor("astra")
    job = loop.jobs.submit(actor, "extract", {"path": "memory/L1.md", "question": "q"})
    args = {"request": "Identical source", "ordinal": 1}
    try:
        original = await loop.model_api(actor, job, args)
        latest = loop.store.latest
        monkeypatch.setattr(
            loop.store,
            "latest",
            lambda kind, *a, **kw: None if kind == "reader.planned" else latest(kind, *a, **kw),
        )
        assert (await loop.model_api(actor, job, args))["call_id"] == original["call_id"]
        assert len(requests) == 1
        with pytest.raises(ValueError, match="Reader ordinal reused"):
            await loop.model_api(actor, job, {**args, "request": "Changed source"})
    finally:
        await loop.models.aclose()
        loop.store.close()
