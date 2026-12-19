"""A new instruction can arrive while the preceding investigation is still running."""

import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_delivery import done
from test_message_routing import prepare
from test_models_context import Scripted, reply


def background(loop, recipient, sender="tool:edit_file"):
    quiet = sender == "tool:edit_file"
    loop.messages.deliver(
        sender,
        recipient,
        "Earlier evidence is still available",
        message_id="late",
        kind="tool_result" if quiet else "message",
        metadata={"origin": "old", "attention": False} if quiet else {"origin": "old"},
    )


@pytest.mark.parametrize("sender", ["tool:edit_file", "lead"])
@pytest.mark.parametrize("user_first", [False, True])
async def test_user_task_wins_over_late_input_in_either_order(tmp_path, sender, user_first):
    provider = Scripted(reply(""))
    loop = Loop(tmp_path, provider)
    owner = Actor("astra")
    loop.agents.create("lead", "sol", "Research the question", principal=owner)
    loop.models.grant(3)
    loop.messages.deliver("user", "astra", "Earlier objective", message_id="old")
    await loop.advance(owner, loop.ready(owner))
    if not user_first:
        background(loop, "astra", sender)
    loop.messages.deliver("user", "astra", "Compare the two projects", message_id="new")
    if user_first:
        background(loop, "astra", sender)
    loop.store.close()

    loop = Loop(tmp_path, provider)
    try:
        await loop.advance(owner, loop.ready(owner))
        old, current = loop.turns(owner)
        assert old["origin"] == loop.package("late")["metadata"]["origin"] == "old"
        assert current["origin"] == "new"
        assert current["input_ids"] == (["new", "late"] if user_first else ["late", "new"])
        assert "Earlier evidence is still available" in json.dumps(provider.requests[-1]["input"])
        history = loop.store.by_key("turn-history:" + current["id"])
        assert history["data"]["episode"] == "new"
        assert loop.monitoring_context(owner, current)["origin_message"]["id"] == "new"

        job = loop.jobs.submit(
            owner,
            "extract",
            {"path": "memory/L1.md", "question": "Check dates"},
            turn=current["id"],
        )
        provider.result = reply("Dates checked")
        result = await loop.model_api(owner, job, {"request": "Check dates", "ordinal": 1})
        assert result["provenance"]["overall_objective"] == "Compare the two projects"
        assert "Earlier objective" not in json.dumps(provider.requests[-1]["input"])
        assert loop.store.events("model.started")[-1]["data"]["origin"] == "new"
    finally:
        loop.store.close()


async def test_latest_user_direction_follows_delegation_into_a_mixed_inbox(tmp_path):
    provider = Scripted(reply("---\ntarget: lead\n---\nCompare their timelines"))
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    owner, lead = Actor("astra"), Actor("lead")
    loop.agents.create("lead", "sol", "Own the comparison", principal=owner)
    loop.models.grant(2)
    await loop.jobs.start()
    try:
        background(loop, "lead")
        loop.messages.deliver("user", "astra", "Compare the projects", message_id="first")
        loop.messages.deliver("user", "astra", "Focus on the dates", message_id="latest")
        loop.request_contexts()
        (context,) = loop.messages.pending("terra-astra")
        assert context["metadata"]["original_ids"] == ["first", "latest"]
        assert context["metadata"]["origin"] == "latest"
        await loop.advance(owner, loop.ready(owner))
        (send,) = loop.jobs.states()
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        old, assignment = loop.ready(lead)
        assert assignment["metadata"]["origin"] == "latest"
        provider.result = reply("")
        await loop.advance(lead, [old, assignment])
        (turn,) = loop.turns(lead)
        assert turn["origin"] == "latest"
        context = loop.monitoring_context(lead, turn)
        assert context["origin_message"]["text"] == "Focus on the dates"
        assert context["assignment_messages"][0]["text"].endswith("Compare their timelines")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_old_draft_does_not_follow_a_new_answer_to_the_same_recipient(tmp_path):
    owner = Actor("astra")
    loop = Loop(tmp_path, Scripted(reply("New answer")), trusted_tools=sys.platform != "darwin")
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        (loop.agents.path(owner) / "work/old.txt").write_text("Earlier attachment")
        (notice,) = await prepare(
            loop, owner, "draft", ["user"], attachments={"files": ["old.txt"]}, origin="old"
        )
        loop.messages.deliver("user", "astra", "Different question", message_id="new")
        await loop.advance(owner, loop.ready(owner))
        send = next(job for job in loop.jobs.states() if job["turn"] != "draft")
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        (packet,) = loop.messages.pending("user")
        assert packet["metadata"]["origin"] == "new"
        assert not packet["attachments"]
        assert not loop.store.by_key("draft-used:" + notice["metadata"]["job"])
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_timing_review_recovers_the_frozen_assignment_origin(tmp_path, monkeypatch):
    loop = Loop(tmp_path, Scripted())
    lead = Actor("lead")
    loop.agents.create("lead", "sol", "Own the comparison", principal=Actor("astra"))
    background(loop, lead.scope)
    loop.messages.deliver(
        "astra", lead.scope, "Compare dates", message_id="assignment", metadata={"origin": "new"}
    )
    # Interrupt after the review receipt but before the request reaches Terra.
    monkeypatch.setattr(loop.inbox, "publish", lambda *args: None)
    loop.inbox.prepare(lead)
    loop.store.close()

    reopened = Loop(tmp_path, Scripted())
    try:
        reopened.messages.deliver("user", lead.scope, "Later correction", message_id="later")
        reopened.inbox.recover()
        (packet,) = reopened.messages.pending("terra-lead")
        assert packet["metadata"]["original_ids"] == ["late", "assignment"]
        assert packet["metadata"]["origin"] == "new"
        assert not reopened.store.events("model.started")
    finally:
        reopened.store.close()
