import json

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_executable_explain import batch, entry
from test_loop import final
from test_models_context import Scripted
from test_turn_provenance import dispatch


async def answered(loop, *, marked=True, deliver=True, actions=()):
    actor = Actor("astra")
    loop.context.append(
        actor,
        [{"role": "user", "content": "OLD BULK EVIDENCE " * 10_000}],
        key="old-evidence",
    )
    loop.messages.deliver(
        "user", "astra", "Original exact question; keep its date.", message_id="question"
    )
    loop.store.event(
        "turn.received",
        "astra",
        {"turn": "answer", "inputs": ["question"]},
        key="turn-received:answer",
    )
    body = (
        "---\ntarget: user\n" + ("kind: answer\n" if marked else "") + "---\nThe qualified answer."
    )
    turn = dispatch(loop, actor, "answer", [*actions, final(body)], inputs=["question"])
    send = next(j for j in loop.jobs.states() if j["name"] == "send_message")
    if deliver:
        await loop.delivery.publish_message(actor, send, {"recipient": "user"})
    return turn, send


def late(
    loop,
    *,
    ident="late",
    origin="question",
    sender="specialist",
    text="A material correction: the agreement was unsigned.",
):
    loop.messages.deliver(sender, "astra", text, message_id=ident, metadata={"origin": origin})
    return loop.package(ident)


async def test_after_answer_uses_exact_small_context_and_never_buys_preparation_compaction(
    tmp_path, monkeypatch
):
    loop = Loop(tmp_path, Scripted({"status": "completed", "output": [final("")]}))
    actor = Actor("astra")
    try:
        await answered(loop)
        package = late(loop)
        native_before = loop.context.history(actor)
        request, _ = loop.context.request(actor, [package])
        text = json.dumps(request["input"])
        assert "Original exact question; keep its date." in text
        assert "The qualified answer." in text and "agreement was unsigned" in text
        assert "OLD BULK EVIDENCE" not in text and len(text) < 10_000
        assert loop.context.history(actor) == native_before
        prefix = request["input"][:-1]

        async def forbidden_compaction(*args, **kwargs):
            raise AssertionError(
                "A small continuation must not first compact the full audit history"
            )

        monkeypatch.setattr(loop.context, "compact", forbidden_compaction)
        loop.models.grant(1)
        await loop.advance(actor, [package])
        turn = loop.turns(actor)[-1]
        assert turn["status"] == "completed" and turn["idle"]
        assert len(loop.models.provider.requests) == 1
        next_package = late(loop, ident="late-2", text="Additional supporting context.")
        next_request, _ = loop.context.request(actor, [next_package])
        assert next_request["input"][: len(prefix)] == prefix
        assert "agreement was unsigned" in json.dumps(next_request["input"])
        assert not loop.store.events("context.compaction_plan")
    finally:
        loop.store.close()


@pytest.mark.parametrize("marked,delivered", [(False, True), (True, False)])
async def test_progress_and_undelivered_answers_do_not_change_working_view(
    tmp_path, marked, delivered
):
    loop = Loop(tmp_path, Scripted())
    try:
        await answered(loop, marked=marked, deliver=delivered)
        request, _ = loop.context.request(Actor("astra"), [late(loop)])
        assert "OLD BULK EVIDENCE" in json.dumps(request["input"])
        assert not loop.store.events("context.working")
    finally:
        loop.store.close()


async def test_new_directions_and_other_assignment_restore_full_context(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        await answered(loop)
        other = late(loop, ident="other", origin="another-question")
        request, _ = loop.context.request(actor, [other])
        assert "OLD BULK EVIDENCE" in json.dumps(request["input"])
        user = late(
            loop, ident="new-user", sender="user", text="New instruction: revise the comparison."
        )
        old = late(loop)
        request, _ = loop.context.request(actor, [old, user])
        assert "OLD BULK EVIDENCE" in json.dumps(request["input"])
        assert "revise the comparison" in json.dumps(request["input"])
        loop.store.event(
            "turn.received",
            "astra",
            {"turn": "new", "inputs": [user["id"]]},
            key="turn-received:new",
        )
        assert loop.context.after_answer(actor, [old]) is None
    finally:
        loop.store.close()


async def test_answer_actions_keep_native_pairs_and_late_correction_can_be_delivered(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        action = batch(entry("read_file", path="work/pending.txt"))
        await answered(loop, actions=[action])
        p = late(loop)
        request, _ = loop.context.request(actor, [p])
        assert [i for i in request["input"] if i.get("type") == "function_call"] == [action]
        outputs = [i for i in request["input"] if i.get("type") == "function_call_output"]
        assert len(outputs) == 1 and outputs[0]["call_id"] == action["call_id"]
        loop.store.event(
            "turn.received",
            "astra",
            {"turn": "correct", "inputs": [p["id"]]},
            key="turn-received:correct",
        )
        dispatch(
            loop,
            actor,
            "correct",
            [
                final(
                    "---\ntarget: user\nkind: answer\n---\nCorrection: the agreement was unsigned."
                )
            ],
            inputs=[p["id"]],
        )
        send = next(j for j in loop.jobs.states() if j["turn"] == "correct")
        await loop.delivery.publish_message(actor, send, {"recipient": "user"})
        messages = loop.messages.pending("user")
        assert len(messages) == 2 and "Correction" in loop.store.read(messages[-1]["body"]).decode()
        assert loop.agents.get(actor)["id"] == "astra"
        assert (
            loop.jobs.get(next(j["id"] for j in loop.jobs.states() if j["name"] == "read_file"))[
                "status"
            ]
            == "prepared"
        )
    finally:
        loop.store.close()


async def test_long_continuation_and_new_approved_memo_restore_normal_policy(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        await answered(loop)
        package = late(loop)
        loop.context.request(actor, [package])
        loop.context.append(
            actor, [{"role": "user", "content": "later " * 260_000}], key="large-later-work"
        )
        assert loop.context.after_answer(actor, [package]) is None
        loop.models.grant(1)
        assert await loop.context.compact(actor, loop.models, force=True)
        assert loop.context.after_answer(actor, [package]) is None
        request, _ = loop.context.request(actor, [package])
        assert "Owner-approved working memo" in json.dumps(request["input"])
        assert "later later later" not in json.dumps(request["input"])
    finally:
        loop.store.close()
