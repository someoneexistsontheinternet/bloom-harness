import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory_files import MemoryFiles
from bloom41.shadow import ALIGN, PROBE, Cutovers
from bloom41.store import digest
from test_loop import call, final
from test_memory import receive
from test_memory_files import edit
from test_models_context import reply


class Checker:
    simulated = True

    def __init__(self, *, action=False, reject=False):
        self.requests, self.action, self.reject = [], action, reject

    async def generate(self, request):
        self.requests.append(request)
        text = request["input"][-1]["content"]
        if ALIGN in text:
            if self.action:
                return {
                    "status": "completed",
                    "output": [
                        call("bash", {"command": "should never execute"}, "bad"),
                        final("---\nalignment: accept\n---\nOkay"),
                    ],
                }, []
            return reply(
                "---\nalignment: "
                + ("revise" if self.reject else "accept")
                + "\n---\nThe user's goal, qualification and pending check remain represented."
            ), []
        return reply(
            "Continue the original delivery task; preserve keyboard access and the pending test check."
        ), []


def setup(loop):
    actor = Actor("astra")
    loop.context.snapshot(actor)
    receive(
        loop,
        actor,
        "user",
        "Keep keyboard access and confirm tests before claiming completion.",
        "question",
    )
    loop.store.event(
        "turn.state",
        "definition",
        {"id": "definition", "scope": "astra", "origin": "question", "status": "completed"},
        key="definition",
    )
    edit(
        MemoryFiles(loop.store),
        "definition",
        {
            "path": "memory/L1/question.md",
            "text": "# Deliver feature\nKeyboard access is required. Tests remain pending.",
        },
    )
    loop.context.append(
        actor,
        [
            {
                "role": "user",
                "content": "Saved raw tool output:\n"
                + "A bulky captured document paragraph. " * 8000,
            }
        ],
        key="bulky-tool",
    )
    loop.models.grant(8)
    return actor


async def test_shadow_keeps_catalog_and_catches_up_late_history_memory_and_delivery(tmp_path):
    loop = Loop(tmp_path, Checker())
    actor = setup(loop)
    cutover = Cutovers(loop.context, loop.models, threshold=2000)
    try:
        row = cutover.prepare(actor, force=True)
        before = loop.context.snapshot(actor)
        checked = await cutover.check(row)
        assert checked["kind"] == "context.shadow_checked"
        old = loop.store.json(row["data"]["old_request"])
        assert all(
            r["instructions"] == old["instructions"] and r["tools"] == old["tools"]
            for r in loop.models.provider.requests
        )
        send = {
            "id": "old-send",
            "origin": "question",
            "final": loop.store.put("A pending update", "text/plain"),
        }
        loop.outbox.intend(actor, send, "send-one", "user")
        loop.outbox.reject("send-one", "Delivery did not happen")
        receive(
            loop, actor, "user", "A later correction: retain screen-reader labels as well.", "late"
        )
        late_history = loop.store.latest("history.appended", actor.scope)
        edit(
            MemoryFiles(loop.store),
            "late-memory",
            {
                "path": "memory/entities/user.md",
                "text": "# User\nPreserve the exact accessibility requirements.",
            },
        )
        promoted = cutover.promote(row)
        assert promoted["kind"] == "context.shadow_promoted"
        snapshot = loop.context.snapshot(actor)
        assert snapshot["key"] != before["key"]
        assert snapshot["data"]["through"] == late_history["seq"]
        text = json.dumps(loop.context.history(actor))
        assert text.count("A later correction") == 1
        assert "Preserve the exact accessibility requirements" in text
        assert "| failed |" in text
        assert "bulky captured document" not in text
        assert not loop.jobs.states() and len(loop.store.events("model.started")) == 2
        assert cutover.promote(row)["key"] == promoted["key"]
        assert cutover.promote(row)["data"] == promoted["data"]
        assert not cutover.prepare(actor)
    finally:
        loop.store.close()


async def test_promotion_retries_only_the_local_compare_after_a_race(tmp_path, monkeypatch):
    loop = Loop(tmp_path, Checker())
    actor = setup(loop)
    cutover = Cutovers(loop.context, loop.models, threshold=2000)
    row = cutover.prepare(actor, force=True)
    await cutover.check(row)
    compare = loop.store.compare_and_event
    raced = False

    def racing(*args, **kwargs):
        nonlocal raced
        if not raced:
            raced = True
            loop.context.append(
                actor,
                [{"role": "user", "content": "A result arriving during promotion"}],
                key="racing-result",
            )
        return compare(*args, **kwargs)

    try:
        monkeypatch.setattr(loop.store, "compare_and_event", racing)
        assert cutover.promote(row) is None
        assert loop.context.snapshot(actor)["key"] == row["data"]["base_snapshot"]
        assert cutover.promote(row)
        assert (
            json.dumps(loop.context.history(actor)).count("A result arriving during promotion") == 1
        )
        assert len(loop.models.provider.requests) == 2
    finally:
        loop.store.close()


@pytest.mark.parametrize("action,reject", [(True, False), (False, True)])
async def test_check_cannot_execute_actions_and_failed_alignment_keeps_old_context(
    tmp_path, action, reject
):
    loop = Loop(tmp_path, Checker(action=action, reject=reject))
    actor = setup(loop)
    cutover = Cutovers(loop.context, loop.models, threshold=2000)
    try:
        row = cutover.prepare(actor, force=True)
        result = await cutover.check(row)
        assert result["kind"] == "context.shadow_rejected"
        assert cutover.promote(row) is None
        assert loop.context.snapshot(actor)["key"] == row["data"]["base_snapshot"]
        assert not loop.jobs.states()
        assert not loop.messages.pending("user")
        assert not cutover.prepare(actor)
    finally:
        loop.store.close()


async def test_restart_after_snapshot_publication_does_not_rebuy_or_rewrite(tmp_path, monkeypatch):
    provider = Checker()
    loop = Loop(tmp_path, provider)
    actor = setup(loop)
    cutover = Cutovers(loop.context, loop.models, threshold=2000)
    row = cutover.prepare(actor, force=True)
    await cutover.check(row)
    original = loop.store.event

    def interrupted(kind, *args, **kwargs):
        if kind == "context.shadow_promoted":
            raise RuntimeError("Stopped after snapshot publication")
        return original(kind, *args, **kwargs)

    monkeypatch.setattr(loop.store, "event", interrupted)
    with pytest.raises(RuntimeError, match="Stopped after"):
        cutover.promote(row)
    saved = loop.context.snapshot(actor)
    loop.store.close()
    resumed = Loop(tmp_path, provider)
    try:
        result = Cutovers(resumed.context, resumed.models, threshold=2000).promote(
            resumed.store.latest("context.shadow_started", actor.scope)
        )
        assert result["data"]["snapshot_key"] == saved["key"]
        assert resumed.context.snapshot(actor)["data"]["prefix"] == saved["data"]["prefix"]
        assert len(provider.requests) == 2
    finally:
        resumed.store.close()


async def test_active_turn_defers_promotion_and_new_generation_invalidates_candidate(tmp_path):
    loop = Loop(tmp_path, Checker())
    actor = setup(loop)
    cutover = Cutovers(loop.context, loop.models, threshold=2000)
    try:
        row = cutover.prepare(actor, force=True)
        await cutover.check(row)
        loop.save_turn(
            {
                "id": "active",
                "agent": "astra",
                "branch": None,
                "scope": "astra",
                "status": "prepared",
            }
        )
        assert cutover.promote(row) is None
        loop.save_turn(loop.turn("active"), status="completed")
        old = loop.context.snapshot(actor)
        loop.store.event("context.snapshot", actor.scope, old["data"], key="newer-generation")
        assert cutover.promote(row)["kind"] == "context.shadow_rejected"
        assert loop.context.snapshot(actor)["key"] == "newer-generation"
    finally:
        loop.store.close()


async def test_scheduler_delivers_while_background_check_waits(tmp_path, monkeypatch):
    delivered = asyncio.Event()

    class Concurrent(Checker):
        async def generate(self, request):
            if request["input"][-1]["content"] == PROBE:
                await delivered.wait()
                return await super().generate(request)
            if ALIGN in str(request["input"][-1]["content"]):
                return await super().generate(request)
            self.requests.append(request)
            return reply("---\ntarget: user\n---\nThe requested progress update is delivered."), []

    loop = Loop(
        tmp_path,
        Concurrent(),
        heartbeat=0.01,
        shadow_threshold=2000,
        trusted_tools=sys.platform != "darwin",
    )
    actor = setup(loop)
    monkeypatch.setattr(loop, "request_contexts", lambda: None)
    loop.messages.deliver(
        "user",
        "astra",
        "Send the progress update now.",
        message_id="next",
        metadata={"urgent": True},
    )

    async def observe():
        for _ in range(1000):
            if loop.messages.pending("user"):
                assert not loop.store.events("context.shadow_checked")
                delivered.set()
                return
            await asyncio.sleep(0.01)
        raise AssertionError("Normal delivery waited for a shadow check")

    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(loop.run(seconds=12))
            group.create_task(observe())
        assert loop.store.events("context.shadow_promoted")
        assert len(loop.messages.pending("user")) == 1
        assert not [t for t in loop.turns(actor) if t["status"] != "completed"]
        assert len(loop.store.events("model.started")) == 3
        assert not loop.shadow_tasks
    finally:
        loop.store.close()


async def test_scheduler_shutdown_settles_shadow_and_keeps_original_view(tmp_path, monkeypatch):
    checking = asyncio.Event()

    class Waiting(Checker):
        async def generate(self, request):
            if request["input"][-1]["content"] == PROBE:
                checking.set()
                await asyncio.Event().wait()
            return reply("---\ntarget: user\n---\nUseful work continues."), []

    loop = Loop(
        tmp_path,
        Waiting(),
        heartbeat=0.01,
        shadow_threshold=2000,
        trusted_tools=sys.platform != "darwin",
    )
    actor = setup(loop)
    before = loop.context.snapshot(actor)
    monkeypatch.setattr(loop, "request_contexts", lambda: None)
    loop.messages.deliver("user", "astra", "Send an update.", message_id="next")

    async def stop_when_delivered():
        for _ in range(1000):
            if checking.is_set() and loop.messages.pending("user"):
                loop.stopping = True
                return
            await asyncio.sleep(0.01)
        raise AssertionError("Expected a live check and delivered ordinary work before shutdown")

    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(loop.run(seconds=12))
            group.create_task(stop_when_delivered())
        assert loop.messages.pending("user")
        assert loop.context.snapshot(actor)["key"] == before["key"]
        assert loop.store.events("context.shadow_rejected")
        started = loop.store.events("model.started")
        settled = loop.store.events("model.completed") + loop.store.events("model.failed")
        assert {r["subject"] for r in started} == {r["subject"] for r in settled}
        count_before = len(started)
        loop.stopping = False
        await loop.run(seconds=0.1)
        assert len(loop.store.events("model.started")) == count_before
    finally:
        loop.store.close()
