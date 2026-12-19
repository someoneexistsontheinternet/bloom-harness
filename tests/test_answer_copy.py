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


def dispatch(loop, actor, ident, output, *, inputs=(), origin="question"):
    # Reproduce the real scheduler's receipt boundary so consumed older user or
    # urgent messages cannot look like newly arrived preemption of this turn.
    loop.store.event(
        "turn.received",
        actor.scope,
        {"turn": ident, "inputs": list(inputs)},
        key="turn-received:" + ident,
    )
    return dispatch_turn(loop, actor, ident, output, inputs=inputs, origin=origin)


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
async def test_user_answer_does_not_wait_for_peer_copy_and_replay_is_idempotent(
    tmp_path, peer_fails
):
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
        question = loop.messages.deliver(
            "user", "astra", "Explain the plan and its constraints.", message_id="question"
        )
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
            "lead",
            "astra",
            "A later useful result.",
            message_id="later",
            metadata={"origin": "question"},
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


async def missing_body(loop):
    dispatch(
        loop,
        Actor("astra"),
        "missing-body",
        [batch(entry("send_message", recipient="user"), entry("send_message", recipient="lead"))],
    )
    for job in list(loop.jobs.states()):
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
    await loop.notify_jobs()
    repairs = [
        p
        for p in loop.messages.pending("astra")
        if p["metadata"].get("required_action") == "final_message"
    ]
    assert len(repairs) == 2
    assert not loop.messages.pending("user") and not loop.messages.pending("lead")
    return repairs


async def test_missing_body_fanout_survives_restart_and_repairs_once(tmp_path):
    loop = setup(tmp_path)
    await loop.jobs.start()
    repairs = await missing_body(loop)
    await loop.jobs.close()
    loop.store.close()
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        body = "---\ntarget: user\nkind: answer\nurgent: true\n---\nThe actual answer, supplied after the missing-body repair."
        dispatch(loop, Actor("astra"), "repaired", [final(body)], inputs=[p["id"] for p in repairs])
        sends = [j for j in loop.jobs.states() if j["turn"] == "repaired"]
        assert {j["arguments"]["recipient"] for j in sends} == {"user", "lead"}
        for job in sends:
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        (user,), (peer,) = loop.messages.pending("user"), loop.messages.pending("lead")
        assert user["body"] == peer["body"] and loop.store.read(user["body"]).decode() == body
        loop.dispatch(Actor("astra"), loop.turn("repaired"))
        assert len(loop.messages.pending("user")) == len(loop.messages.pending("lead")) == 1
        assert bypass(peer) and not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize(
    "mode", ["new-user", "different-target", "explicit-routing", "partial-repair"]
)
async def test_missing_body_fanout_does_not_capture_an_unrelated_or_redirected_message(
    tmp_path, mode
):
    loop = setup(tmp_path)
    loop.agents.create("other", "sol", "A separate task", principal=Actor("astra"))
    await loop.jobs.start()
    try:
        repairs = await missing_body(loop)
        inputs = [p["id"] for p in repairs]
        target, actions = "user", []
        if mode == "new-user":
            inputs.append(
                loop.messages.deliver("user", "astra", "New request", message_id="new")["id"]
            )
        elif mode == "different-target":
            target = "other"
        elif mode == "explicit-routing":
            actions = [batch(entry("send_message", recipient="user"))]
        else:
            inputs = inputs[:1]
        dispatch(
            loop,
            Actor("astra"),
            "next",
            [*actions, final(f"---\ntarget: {target}\n---\nA different message.")],
            inputs=inputs,
        )
        sends = [
            j for j in loop.jobs.states() if j["turn"] == "next" and j["name"] == "send_message"
        ]
        assert [j["arguments"]["recipient"] for j in sends] == [target]
        assert not loop.messages.pending("lead")
    finally:
        await loop.jobs.close()
        loop.store.close()
