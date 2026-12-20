import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.models import ModelFailure
from bloom41.tasks import Tasks
from test_delivery import done
from test_executable_explain import batch, entry
from test_models_context import Scripted, reply
from test_task_memory_scopes import assign


async def advance(loop, actor, sender, ident, origin=None):
    loop.messages.deliver(
        sender,
        actor.scope,
        "Instruction " + ident,
        message_id=ident,
        metadata={"origin": origin} if origin else {},
    )
    await loop.advance(actor, [loop.package(ident)])
    return loop.turns(actor)[-1]


@pytest.mark.parametrize("sender", ["tool:search", "lead"])
async def test_late_old_report_cannot_revert_new_task_after_restart(tmp_path, sender):
    provider = Scripted(reply(""))
    loop = Loop(tmp_path, provider)
    astra = Actor("astra")
    loop.models.grant(5)
    await advance(loop, astra, "user", "old")
    await advance(loop, astra, "user", "new")
    loop.store.close()
    loop = Loop(tmp_path, provider)
    try:
        turn = await advance(loop, astra, sender, "late", "old")
        assert turn["origin"] == "new"
        assert loop.package("late")["metadata"]["origin"] == "old"
        assert "Instruction late" in json.dumps(provider.requests[-1]["input"])
        job = loop.jobs.submit(
            astra, "extract", {"path": "unused", "question": "Dates"}, turn=turn["id"]
        )
        result = await loop.model_api(astra, job, {"request": "Dates", "ordinal": 1})
        assert result["provenance"]["overall_objective"] == "Instruction new"
        assert len(loop.store.events("task.created")) == 2
    finally:
        loop.store.close()


async def test_owner_refinement_advances_sol_but_delayed_old_assignment_does_not(tmp_path):
    provider = Scripted(reply(""))
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    astra, lead = Actor("astra"), Actor("lead")
    loop.agents.create("lead", "sol", "Own the work", principal=astra)
    loop.models.grant(8)
    await loop.jobs.start()
    try:
        await advance(loop, astra, "user", "old")
        await advance(loop, lead, "astra", "assign-old", "old")
        await advance(loop, astra, "user", "new")
        await advance(loop, lead, "astra", "assign-new", "new")
        late = await advance(loop, lead, "astra", "delayed-old", "old")
        assert late["origin"] == "new"
        provider.result = reply("---\ntarget: lead\n---\nRevisit the earlier question")
        await advance(loop, astra, "user", "refine-old", "old")
        send = loop.jobs.states()[-1]
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        packet = loop.messages.pending(lead)[-1]
        provider.result = reply("")
        await loop.advance(lead, [packet])
        turn = loop.turns(lead)[-1]
        assert turn["origin"] == "old" and turn["focus_anchor"] == "refine-old"
        job = loop.jobs.submit(
            lead, "extract", {"path": "unused", "question": "Dates"}, turn=turn["id"]
        )
        result = await loop.model_api(lead, job, {"request": "Dates", "ordinal": 1})
        objective = result["provenance"]["overall_objective"]
        assert "Instruction old" in objective and "Instruction refine-old" in objective
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("text", ["An older-task addendum", ""])
async def test_explicit_task_scopes_actions_without_changing_focus_or_input_receipt(tmp_path, text):
    provider = Scripted(reply(""))
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    astra = Actor("astra")
    loop.models.grant(3)
    await loop.jobs.start()
    try:
        old = await advance(loop, astra, "user", "old")
        await advance(loop, astra, "user", "new")
        final = f"---\ntask: {old['task']}\ntarget: user\nkind: answer\n---\n{text}"
        provider.result = {
            "status": "completed",
            "output": [batch(entry("read_file", path="memory/L0.md")), *reply(final)["output"]],
        }
        turn = await advance(loop, astra, "tool:search", "late", "old")
        assert turn["origin"] == "old" and turn["input_origin"] == "new"
        assert Tasks(loop.store).focus(astra)["origin"] == "new"
        model = loop.store.by_key("model-started:" + turn["id"])
        assert model["data"]["origin"] == "new"
        for job in loop.jobs.states():
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        messages = loop.messages.pending("user")
        assert len(messages) == bool(text)
        if text:
            assert messages[0]["metadata"]["origin"] == "old"
            assert loop.context.after_answer(astra, [loop.package("late")]) is None
        else:
            assert not turn["message_has_body"]
            assert not loop.outbox.audit()["untracked_authored_turns"]
        assert loop.store.read(turn["final"]).decode() == final
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_unassigned_task_is_a_visible_repair_without_side_effects(tmp_path):
    provider = Scripted(reply(""))
    loop = Loop(tmp_path, provider)
    astra, lead = Actor("astra"), Actor("lead")
    loop.agents.create("lead", "sol", "Investigate", principal=astra)
    assign(loop, "user", astra, "other")
    loop.models.grant(1)
    provider.result = {
        "status": "completed",
        "output": [
            batch(entry("bash", command="echo should-not-run")),
            *reply("---\ntask: other\n---\nWrong scope")["output"],
        ],
    }
    try:
        turn = await advance(loop, lead, "astra", "own-assignment")
        assert "not been assigned" in turn["protocol_error"]
        assert not loop.jobs.states()
        assert not loop.actor_blocked(lead)
        assert any(
            "not been assigned" in loop.store.read(p["body"]).decode()
            for p in loop.messages.pending(lead)
        )
    finally:
        loop.store.close()


async def test_operator_resume_keeps_the_original_task(tmp_path):
    class Interrupted(Scripted):
        async def generate(self, request):
            raise ModelFailure("Deliberate offline transport interruption")

    loop = Loop(tmp_path, Interrupted())
    astra = Actor("astra")
    loop.models.grant(1)
    try:
        turn = await advance(loop, astra, "user", "question")
        assert turn["status"] == "blocked"
        loop.resume(astra, "Inspected failed receipt")
        recovery = next(p for p in loop.messages.pending(astra) if p["sender"] == "system")
        assert recovery["metadata"]["origin"] == "question"
        assert loop.agents.task_origin(astra, [recovery]) == "question"
        assert Tasks(loop.store).register(astra, [recovery], "question") == turn["task"]
        assert len(loop.store.events("task.created")) == 1
    finally:
        loop.store.close()
