import asyncio
import json
import re

import pytest

from bloom41.agents import Actor, Agents
from bloom41.loop import Loop
from bloom41.memory_files import MemoryFiles
from bloom41.models import Models
from bloom41.recall import MemoryRecall
from bloom41.store import Store
from test_memory_files import edit
from test_models_context import reply


class Selector:
    simulated = True

    def __init__(self, *, slow=False):
        self.requests, self.active, self.peak, self.slow = [], 0, 0, slow

    async def generate(self, request):
        self.requests.append(request)
        self.active += 1
        self.peak = max(self.peak, self.active)
        text = request["input"][0]["content"][0]["text"]
        try:
            await asyncio.sleep(0.08 if self.slow and "Slow" in text else 0.005)
            ids = sorted(
                set(re.findall(r"^(task\d+|(?:entity|lesson|history):[^\n]+)$", text, re.M))
            )
            return reply(json.dumps({"ids": ids})), []
        finally:
            self.active -= 1


def notes(store, count=5):
    Agents(store).bootstrap()
    memory = MemoryFiles(store)
    for n in range(count):
        edit(
            memory,
            "note" + str(n),
            {
                "path": f"memory/L2/lessons/n{n}.md",
                "text": f"# {'Slow' if n == 0 else 'Fast'} cobalt lesson {n}\nScope: warranty research\nDistinct retained qualification {n}.",
            },
        )
    return memory


async def test_parallel_stateless_recall_reuses_exact_shards_across_journal_churn(tmp_path):
    store = Store(tmp_path)
    notes(store, 12)
    provider = Selector()
    models = Models(store, provider)
    models.grant(30)
    recall = MemoryRecall(store, shard_tokens=150)
    try:
        a = await recall.scan(Actor("astra"), "cobalt", models, job_id="first", origin="question")
        purchases = len(store.events("model.started"))
        assert a["shards"] > 1 and provider.peak > 1
        assert "Distinct retained qualification 3" in a["text"]
        assert a["text"].count("Distinct retained qualification 3") == 1
        assert all("max_output_tokens" not in r and not r["tools"] for r in provider.requests)
        store.event("irrelevant.receipt", "root", {"done": True}, key="unrelated")
        store.event(
            "job.state",
            "recall-result",
            {
                "id": "recall-result",
                "agent": "astra",
                "name": "recall_memory",
                "status": "completed",
                "result": store.put_payload(a),
            },
            key="job:recall-result",
        )
        b = await recall.scan(Actor("astra"), "cobalt", models, job_id="second", origin="question")
        assert len(store.events("model.started")) == purchases
        assert b["cache_hits"] == b["shards"] and b["selector_calls"] == []
        assert a["selected"] == b["selected"]
        assert not store.db.execute("SELECT * FROM trace_fts WHERE kind='tool'").fetchall()
        assert (
            await recall.scan(Actor("astra"), "cobalt", models, job_id="second", origin="question")
            == b
        )
        with pytest.raises(ValueError, match="changed identity"):
            await recall.scan(Actor("astra"), "different", models, job_id="second")
        assert all(r["data"]["origin"] == "question" for r in store.events("model.started"))
    finally:
        store.close()


async def test_timeout_retains_partial_results_and_replay_does_not_repurchase(tmp_path):
    store = Store(tmp_path)
    notes(store, 8)
    provider = Selector(slow=True)
    models = Models(store, provider)
    models.grant(20)
    recall = MemoryRecall(store, timeout=0.025, shard_tokens=128)
    try:
        result = await recall.scan(Actor("astra"), "cobalt", models, job_id="timeout")
        assert result["warnings"] and any("timeout" in w for w in result["warnings"])
        assert "Distinct retained qualification" in result["text"]
        starts = len(store.events("model.started"))
        assert starts == len(store.events("model.completed")) + len(store.events("model.failed"))
        assert store.events("model.failed") and not store.events("model.retry")
        assert await recall.scan(Actor("astra"), "cobalt", models, job_id="timeout") == result
        assert len(store.events("model.started")) == starts
    finally:
        store.close()


async def test_empty_memory_skips_purchase_and_cross_owner_private_profiles_are_filtered(tmp_path):
    store = Store(tmp_path)
    agents = Agents(store)
    agents.bootstrap()
    provider = Selector()
    models = Models(store, provider)
    models.grant(5)
    recall = MemoryRecall(store)
    try:
        empty = await recall.scan(Actor("astra"), "Earlier work", models, job_id="empty")
        assert empty["shards"] == 0 and not provider.requests
        agents.create("lead", "sol", "Research", principal=Actor("astra"))
        memory = MemoryFiles(store)
        edit(
            memory,
            "secret",
            {
                "path": "memory/entities/user.md",
                "text": "# PRIVATE-PREFERENCE-PINEAPPLE\nPrivate observation.",
            },
            actor=Actor("lead"),
        )
        public = await recall.scan(
            Actor("astra"), "PINEAPPLE", models, include_owners=["lead"], job_id="public"
        )
        assert "PRIVATE-PREFERENCE-PINEAPPLE" not in public["text"]
        assert all("PRIVATE-PREFERENCE-PINEAPPLE" not in json.dumps(r) for r in provider.requests)
        agents.create("other", "sol", "Other work", principal=Actor("astra"))
        with pytest.raises(PermissionError):
            await recall.scan(
                Actor("other"), "PINEAPPLE", models, include_owners=["lead"], job_id="denied"
            )
    finally:
        store.close()


async def test_context_ceiling_is_explicit_and_trace_api_enforces_raw_privacy(tmp_path):
    loop = Loop(tmp_path, Selector())
    notes(loop.store, 1)
    loop.models.grant(3)
    try:
        result = await MemoryRecall(loop.store).scan(
            Actor("astra"), "cobalt", loop.models, job_id="small", available_tokens=1
        )
        assert result["omitted"] and "Near the current context ceiling" in result["text"]
        normal = await loop.trace_api(
            Actor("astra"), {}, {"operation": "search", "query": "cobalt"}
        )
        assert normal["format"] == "markdown" and "Historical" not in normal.get("error", "")
        loop.agents.create("lead", "sol", "Other", principal=Actor("astra"))
        with pytest.raises(PermissionError):
            await loop.trace_api(
                Actor("astra"),
                {},
                {"operation": "read", "owner": "lead", "target": "t1", "form": "raw"},
            )
    finally:
        loop.store.close()


async def test_recall_remote_wait_releases_its_root_launch_slot(tmp_path):
    loop = Loop(tmp_path, Selector())
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(actor, job, arguments):
        assert loop.jobs.external_waits[job["id"]] == 1
        entered.set()
        await release.wait()
        return {"result": "done"}

    loop.jobs.handlers["recall_memory"] = handler
    job = loop.jobs.submit(
        Actor("astra"), "recall_memory", {"query": "saved work"}, job_id="recall-job"
    )
    pending = asyncio.create_task(loop.jobs.api(job, "recall_memory", {"query": "saved work"}))
    try:
        await entered.wait()
        assert loop.jobs.external_waits == {job["id"]: 1}
        release.set()
        assert await pending == {"result": "done"}
        assert loop.jobs.external_waits == {} and loop.jobs.pending_effects == {}
    finally:
        release.set()
        await pending
        loop.store.close()
