"""A copied answer is independent delivery, with an ordinary later correction."""

import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.inbox import bypass
from bloom41.loop import Loop
from test_delivery import done
from test_executable_explain import batch, entry
from test_loop import final
from test_models_context import Scripted
from test_turn_provenance import dispatch as dispatch_turn


def dispatch(loop, actor, ident, output, *, inputs=()):
    # Reproduce the real scheduler's receipt boundary so consumed older user or
    # urgent messages cannot look like newly arrived preemption of this turn.
    loop.store.event(
        "turn.received", actor.scope, {"turn": ident, "inputs": list(inputs)},
        key="turn-received:" + ident,
    )
    return dispatch_turn(loop, actor, ident, output, inputs=inputs)


def setup(path):
    loop = Loop(
        path, Scripted(), evidence_view="used-markdown", trusted_tools=sys.platform != "darwin"
    )
    loop.agents.create("lead", "sol", "Investigate the requested outcome", principal=Actor("astra"))
    return loop


def answer(loop, *, inputs=()):
    text = "---\ntarget: user\nkind: answer\nurgent: true\n---\nThe plan is feasible if its dependency is available.\n"
    dispatch(
        loop,
        Actor("astra"),
        "answer",
        [
            batch(entry("send_message", recipient="user"), entry("send_message", recipient="lead")),
            final(text),
        ],
        inputs=inputs,
    )
    sends = {
        j["arguments"]["recipient"]: j
        for j in loop.jobs.states()
        if j["turn"] == "answer" and j["name"] == "send_message"
    }
    assert set(sends) == {"user", "lead"}
    return text, sends


@pytest.mark.parametrize("peer_fails", [False, True])
async def test_user_answer_does_not_wait_for_peer_copy_and_replay_is_idempotent(tmp_path, peer_fails):
    loop = setup(tmp_path)
    gate, entered = asyncio.Event(), asyncio.Event()
    publish = loop.jobs.handlers["publish_message"]

    async def held(actor, job, arguments):
        if arguments["recipient"] == "lead":
            entered.set()
            await gate.wait()
            if peer_fails:
                raise RuntimeError("Simulated peer preparation failure")
        return await publish(actor, job, arguments)

    loop.jobs.handlers["publish_message"] = held
    await loop.jobs.start()
    try:
        text, sends = answer(loop)
        user = await done(loop.jobs, sends["user"]["id"])
        assert user["status"] == "completed"
        await asyncio.wait_for(entered.wait(), 3)
        assert loop.jobs.get(sends["lead"]["id"])["status"] == "running"
        assert not loop.messages.pending("lead")
        (delivered,) = loop.messages.pending("user")
        assert loop.store.read(delivered["body"]).decode() == text

        gate.set()
        peer = await done(loop.jobs, sends["lead"]["id"])
        assert peer["status"] == ("failed" if peer_fails else "completed")
        if not peer_fails:
            (copy,) = loop.messages.pending("lead")
            assert copy["body"] == delivered["body"]
            assert copy["recipient"] == "lead" and bypass(copy)
            loop.inbox.prepare(Actor("lead"))
            assert not loop.store.events("inbox.requested")
            assert loop.inbox.select(Actor("lead"), [copy]) == [copy]
            await publish(Actor("astra"), peer, {"recipient": "lead", "attachments": []})
            assert len(loop.messages.pending("lead")) == 1
        await publish(Actor("astra"), user, {"recipient": "user", "attachments": []})
        assert len(loop.messages.pending("user")) == 1
        assert not loop.store.events("model.started")
    finally:
        gate.set()
        await loop.jobs.close()
        loop.store.close()


async def test_review_addendum_keeps_initial_answer_context_and_does_not_recopy(tmp_path):
    loop = setup(tmp_path)
    await loop.jobs.start()
    try:
        question = loop.messages.deliver("user", "astra", "Explain the plan and its constraints.", message_id="question")
        text, sends = answer(loop, inputs=[question["id"]])
        for send in sends.values():
            assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        (initial,) = loop.messages.pending("user")
        (copy,) = loop.messages.pending("lead")
        feedback = "---\ntarget: astra\nurgent: true\n---\nThe answer omitted the backup path we established; it changes how the plan can be used."
        dispatch(loop, Actor("lead"), "review", [final(feedback)], inputs=[copy["id"]])
        review_job = next(j for j in loop.jobs.states() if j["turn"] == "review")
        assert (await done(loop.jobs, review_job["id"]))["status"] == "completed"
        (review,) = loop.messages.pending("astra")
        assert bypass(review)

        addition = "---\ntarget: user\n---\nOne useful addition: the backup path remains available if the dependency fails."
        dispatch(loop, Actor("astra"), "addition", [final(addition)], inputs=[review["id"]])
        add_job = next(j for j in loop.jobs.states() if j["turn"] == "addition")
        assert (await done(loop.jobs, add_job["id"]))["status"] == "completed"
        replies = loop.messages.pending("user")
        assert len(replies) == 2 and not replies[-1]["metadata"].get("answer")
        assert not loop.messages.pending("lead")
        later = loop.messages.deliver(
            "lead", "astra", "A later useful result.", message_id="later", metadata={"origin": "question"}
        )
        request, _ = loop.context.request(Actor("astra"), [loop.package(later["id"])])
        view = loop.context.request_view(loop.store.put(request))
        assert view["answer"] == initial["id"]
        visible = json.dumps(request["input"])
        assert "The plan is feasible" in visible and "backup path remains available" in visible
        assert not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()
