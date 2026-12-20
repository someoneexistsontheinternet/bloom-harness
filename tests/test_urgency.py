"""Attention must not destroy a ready answer or revoke a queued delivery."""

import sys

import pytest

from bloom41.agents import Actor
from bloom41.cli import main
from bloom41.inbox import bypass
from bloom41.loop import Loop
from bloom41.messages import supersession
from test_delivery import done
from test_models_context import Scripted, reply


@pytest.mark.parametrize("during", [True, False])
@pytest.mark.parametrize("sender", ["user", "lead"])
async def test_new_input_preserves_authored_delivery(tmp_path, during, sender):
    body = "---\ntarget: user\n---\nA ready answer; useful refinements can follow."

    def update():
        loop.messages.deliver(
            sender,
            "astra",
            "Please review this additional observation.",
            message_id="feedback",
            metadata={"urgent": True, "origin": "question"},
        )

    class Provider(Scripted):
        async def generate(self, request):
            if during:
                update()
            return reply(body), []

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    loop.agents.create("lead", "sol", "Investigate", principal=actor)
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        loop.messages.deliver("user", "astra", "Question", message_id="question")
        await loop.advance(actor, loop.ready(actor))
        if not during:
            update()
        (turn,) = loop.turns(actor)
        assert turn["supersession_policy"] == "explicit" and not turn["superseded"]
        (send,) = loop.jobs.states()
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        (message,) = loop.messages.pending("user")
        assert loop.store.read(message["body"]).decode() == body
        assert bypass(loop.package("feedback"))
        assert not loop.store.by_key("message-consumed:feedback")
        assert len(loop.store.events("model.started")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def prepared(loop):
    loop.models.grant(1)
    loop.messages.deliver("user", "astra", "Question", message_id="question")
    await loop.advance(Actor("astra"), loop.ready(Actor("astra")))
    return loop.turns(Actor("astra"))[0], loop.jobs.states()[0]


@pytest.mark.parametrize("scope", ["turns", "tasks"])
async def test_explicit_user_stop_revokes_only_matching_unstarted_send(tmp_path, scope):
    loop = Loop(tmp_path, Scripted(reply("---\ntarget: user\n---\nReady")))
    try:
        turn, send = await prepared(loop)
        ident = turn["id"] if scope == "turns" else turn["origin"]
        loop.messages.deliver(
            "user",
            "astra",
            "Stop this work",
            message_id="stop",
            metadata={"supersedes": {scope: [ident], "reason": "The premise changed"}},
        )
        assert bypass(loop.package("stop"))
        await loop.jobs.pump()
        assert loop.jobs.get(send["id"])["status"] == "cancelled"
        assert not loop.messages.pending("user")
        # Native output is preserved; cancellation is not permission to replay it.
        assert loop.store.by_key("turn-history:" + turn["id"])
    finally:
        loop.store.close()


async def test_other_task_stop_does_not_revoke_this_answer(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    try:
        turn, send = await prepared(loop)
        loop.messages.deliver("user", "astra", "Another question", message_id="other")
        loop.messages.deliver(
            "user",
            "astra",
            "Stop the other question",
            message_id="stop",
            metadata={"supersedes": {"tasks": ["other"], "reason": "No longer needed"}},
        )
        assert not loop.preempted(Actor("astra"), turn)
        assert loop.admit_job(send)
    finally:
        loop.store.close()


async def test_peer_cannot_turn_urgency_into_supersession(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    try:
        _, send = await prepared(loop)
        with pytest.raises(PermissionError, match="authorized|owner"):
            loop.messages.deliver(
                "lead",
                "astra",
                "Peer feedback",
                message_id="forbidden",
                metadata={
                    "urgent": True,
                    "supersedes": {
                        "tasks": ["question"],
                        "reason": "I would prefer another answer",
                    },
                },
            )
        assert not loop.store.by_key("message-prepare:forbidden")
        assert loop.admit_job(send)
    finally:
        loop.store.close()


async def test_new_policy_survives_restart_and_legacy_policy_remains_frozen(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    turn, send = await prepared(loop)
    loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    try:
        reopened.messages.deliver(
            "user",
            "astra",
            "Another useful question",
            message_id="later",
            metadata={"urgent": True},
        )
        assert reopened.admit_job(send)
        old = {k: v for k, v in reopened.turn(turn["id"]).items() if k != "supersession_policy"}
        assert reopened.preempted(Actor("astra"), old)[0]["id"] == "later"
        assert not reopened.preempted(Actor("astra"), reopened.turn(turn["id"]))
    finally:
        reopened.store.close()


async def test_owner_final_header_can_supersede_a_scoped_assignment(tmp_path):
    text = "---\ntarget: lead\nsupersedes:\n  tasks: [question]\n  reason: Scope changed\n---\nStop this assignment."
    loop = Loop(tmp_path, Scripted(reply(text)), trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Investigate", principal=Actor("astra"))
    await loop.jobs.start()
    try:
        _, send = await prepared(loop)
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        (message,) = loop.messages.pending("lead")
        assert message["metadata"]["supersedes"]["tasks"] == ["question"]
        assert message["sender"] == "astra"
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize(
    "value",
    [True, {}, {"tasks": "question", "reason": "stop"}, {"tasks": ["question"], "reason": ""}],
)
def test_cancellation_scope_must_be_explicit(value):
    with pytest.raises(ValueError):
        supersession(value)


def test_cli_can_post_a_scoped_stop_without_inference(tmp_path, monkeypatch, capsys):
    loop = Loop(tmp_path, Scripted())
    loop.messages.deliver("user", "astra", "Question", message_id="question")
    loop.store.close()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bloom41",
            "--root",
            str(tmp_path),
            "post",
            "Stop this task",
            "--id",
            "stop",
            "--supersede-task",
            "question",
        ],
    )
    main()
    assert "delivered" in capsys.readouterr().out
    reopened = Loop(tmp_path, Scripted())
    try:
        assert reopened.package("stop")["metadata"]["supersedes"]["tasks"] == ["question"]
        assert not reopened.store.events("model.started")
    finally:
        reopened.store.close()
