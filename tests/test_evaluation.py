"""Evaluation ceilings stop the driver, never ask agents to finish their research."""

import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.evaluation import Evaluation, EvaluationPaused
from bloom41.loop import Loop
from bloom41.models import ModelFailure, Models
from bloom41.store import Store
from test_loop import call
from test_models_context import Scripted, reply


async def test_production_needs_no_grant_and_ignores_historical_grants(tmp_path):
    store = Store(tmp_path)
    store.event("budget.granted", "workspace", {"calls": 1}, key="old-grant")
    models = Models(store, Scripted())
    try:
        for n in range(3):
            await models.call(Actor("astra"), {"input": []}, call_id=f"new-{n}")
        assert len(store.events("model.completed")) == 3
        assert not hasattr(models, "allowance")
        assert not store.events("evaluation.configured")
    finally:
        store.close()


async def test_retry_counts_as_a_new_physical_purchase_and_pause_survives_restart(tmp_path):
    class Overloaded(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            raise ModelFailure(
                "Explicit overload", code="server_is_overloaded", uncertain=False, retry_after=0
            )

    store = Store(tmp_path)
    provider = Overloaded()
    models = Models(store, provider)
    evaluation = Evaluation(models, 1)
    try:
        with pytest.raises(EvaluationPaused):
            await asyncio.wait_for(
                evaluation.run(
                    models.call(Actor("astra"), {"input": []}, call_id="first", profile="astra")
                ),
                5,
            )
        assert len(provider.requests) == len(store.events("model.failed")) == 1
        assert len(store.events("evaluation.waiting")) == 1
        assert store.events("evaluation.waiting")[0]["data"]["call"].startswith("retry_")
        assert not store.events("budget.granted")
    finally:
        store.close()
    store = Store(tmp_path)
    models = Models(store, Scripted())
    try:
        resumed = Evaluation(models, 1)
        assert resumed.remaining() == 0
        with pytest.raises(ValueError, match="not reset"):
            Evaluation(models, 2)
        with pytest.raises(ModelFailure, match="purchase intent"):
            await models.call(Actor("astra"), {"input": []}, call_id="first", profile="astra")
        assert not models.provider.requests
    finally:
        store.close()


async def test_nested_tool_purchase_pauses_whole_evaluation_without_budget_feedback(tmp_path):
    provider = Scripted({"status": "completed", "output": [call("lookup", {}, "lookup")]})
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    (loop.agents.path(Actor("astra")) / "tools/lookup.py").write_text(
        'async def run(tool):\n    return await tool.model("Read this saved fact")\n'
    )
    loop.messages.deliver(
        "system",
        "astra",
        "Inspect the saved fact",
        message_id="input",
        kind="tool_result",
        metadata={"urgent": True, "origin": "input"},
    )
    evaluation = Evaluation(loop.models, 1)
    try:
        with pytest.raises(EvaluationPaused):
            await asyncio.wait_for(evaluation.run(loop.run()), 10)
        assert len(provider.requests) == len(loop.store.events("model.completed")) == 1
        assert not loop.store.events("model.failed")
        waiting = loop.store.events("evaluation.waiting")
        assert waiting and all(r["data"]["profile"] == "luna" for r in waiting)
        assert not loop.messages.pending("user")
        assert "remaining_calls" not in loop.status()
        public_requests = json.dumps(provider.requests)
        assert "allowance" not in public_requests and "remaining_calls" not in public_requests
        assert not any("allowance" in (j.get("error") or "") for j in loop.jobs.states())
        assert all(j["status"] in ("completed", "cancelled") for j in loop.jobs.states())
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_completed_purchase_reuse_does_not_consume_evaluation_places(tmp_path):
    store = Store(tmp_path)
    models = Models(store, Scripted(reply("Done")))
    evaluation = Evaluation(models, 1)
    try:
        a = await evaluation.run(models.call(Actor("astra"), {"input": []}, call_id="one"))
        b = await evaluation.run(models.call(Actor("astra"), {"input": []}, call_id="one"))
        assert a == b and len(models.provider.requests) == 1
        assert not store.events("evaluation.paused")
    finally:
        store.close()
