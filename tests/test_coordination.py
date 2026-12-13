"""Useful context requests, scoped monitoring and quiet coordination boundaries."""

import json
import sys

from bloom41.agents import Actor, resource_directory
from bloom41.loop import Loop
from test_delivery import done
from test_loop import call, final
from test_models_context import Scripted


def worker(loop):
    loop.agents.create("worker", "sol", "Own the comparison", principal=Actor("astra"))
    return Actor("worker")


def activity(loop, ident, scope="worker"):
    loop.messages.deliver(
        "system",
        "terra-worker",
        "Retained activity " + ident,
        message_id=ident,
        kind="activity",
        metadata={
            "context_request": {
                "context_for": scope,
                "request_id": ident,
                "original_ids": [],
                "activity_only": True,
            }
        },
    )


def test_peer_reports_and_assignments_skip_automatic_context_but_user_corrections_do_not(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = worker(loop)
    branch = loop.agents.fork(actor, "child", {"input": []}, "Check one source")
    loop.messages.deliver("astra", actor.scope, "Own this task", message_id="assignment")
    loop.messages.deliver(actor.scope, branch.scope, "Check one source", message_id="fork")
    loop.messages.deliver(branch.scope, actor.scope, "Source evidence", message_id="report")
    loop.messages.deliver(actor.scope, "astra", "Completed comparison", message_id="handoff")
    loop.request_contexts()
    assert not loop.store.events("context.requested")
    assert {p["id"] for p in loop.ready(actor)} == {"assignment", "report"}
    assert [p["id"] for p in loop.ready(branch)] == ["fork"]
    loop.messages.deliver("user", actor.scope, "Use this amended scope", message_id="correction")
    loop.request_contexts()
    loop.request_contexts()
    (context,) = loop.store.events("context.requested")
    assert context["data"]["original_ids"] == ["correction"]
    assert {p["id"] for p in loop.ready(actor)} == {"assignment", "report", "correction"}
    loop.store.close()


async def test_plan_activity_keeps_actual_assignment_and_root_addressee_without_waking(tmp_path):
    provider = Scripted(
        {
            "status": "completed",
            "output": [
                call("edit_file", {"path": "work/plan.md", "text": "Make one fork"}, "plan")
            ],
        }
    )
    loop = Loop(tmp_path, provider)
    actor = worker(loop)
    loop.models.grant(1)
    loop.messages.deliver(
        "user", "astra", "Astra: wait; do no parallel research", message_id="root"
    )
    loop.messages.deliver(
        "astra",
        actor.scope,
        "Sol: create one fork and continue your own source work",
        message_id="assignment",
        metadata={"origin": "root"},
    )
    await loop.advance(actor, loop.ready(actor))
    (packet,) = loop.messages.pending("terra-worker")
    record = json.loads(loop.store.read(packet["body"]).decode().split("\n", 1)[1])
    assert record["origin_message"]["recipient"] == "astra"
    assert record["assignment_messages"] == [
        {
            "id": "assignment",
            "sender": "astra",
            "recipient": "worker",
            "text": "Sol: create one fork and continue your own source work",
        }
    ]
    assert not loop.ready(Actor("terra-worker"))
    # A late correction must not change the historical scope of an earlier effect.
    loop.messages.deliver("user", actor.scope, "Different follow-up", message_id="later")
    assert (
        loop.monitoring_context(actor, loop.turns(actor)[0])["assignment_messages"]
        == record["assignment_messages"]
    )
    assert (
        loop.monitoring_context(actor, {**loop.turns(actor)[0], "origin": "unrelated-peer"})[
            "assignment_messages"
        ]
        == record["assignment_messages"]
    )
    loop.store.close()


async def test_direct_terra_request_replies_to_requester_and_preserves_tool_continuation(tmp_path):
    response = "---\ndisposition: deliver\n---\nThe relevant prior evidence is attached."
    provider = Scripted(
        {"status": "completed", "output": [call("read_file", {"path": "work/fact.txt"}, "read")]},
    )
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    actor = worker(loop)
    terra = Actor("terra-worker")
    (loop.agents.path(terra) / "work/fact.txt").write_text("Existing fact")
    for n in range(12):
        activity(loop, f"activity-{n}")
    activity(loop, "unrelated", "another-scope")
    loop.messages.deliver(
        actor.scope,
        terra.scope,
        "Find the earlier evidence relevant to this decision",
        message_id="explicit-context",
        reply_to="astra",
        metadata={"origin": "root"},
    )
    ready = loop.ready(terra)
    assert [p["id"] for p in ready] == [
        "explicit-context",
        *[f"activity-{n}" for n in range(4, 12)],
    ]
    assert len(loop.store.events("message.filed")) == 4
    assert loop.store.by_key("message-prepare:activity-0")
    assert (
        loop.messages.inbox(terra) / "activity-0/message.txt"
    ).read_text() == "Retained activity activity-0"
    loop.models.grant(2)
    await loop.jobs.start()
    try:
        await loop.advance(terra, ready)
        (job,) = [j for j in loop.jobs.states() if j["name"] != "explain_self"]
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        await loop.notify_jobs()
    finally:
        await loop.jobs.close()
        loop.store.close()

    provider.result = {"status": "completed", "output": [final(response)]}
    reopened = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    await reopened.jobs.start()
    try:
        await reopened.advance(terra, reopened.ready(terra))
        request = provider.requests[-1]
        assert "Existing fact" in json.dumps(request["input"])
        assert any(
            i.get("type") == "function_call" and i.get("call_id") == "read"
            for i in request["input"]
        )
        send = next(j for j in reopened.jobs.states() if j["name"] == "send_message")
        assert (await done(reopened.jobs, send["id"]))["status"] == "completed"
        (packet,) = reopened.messages.pending(actor)
        assert reopened.store.read(packet["body"]).decode() == response
        assert packet["metadata"]["request_id"] == "explicit-context"
        assert not reopened.messages.pending("astra")
        reopened.request_contexts()
        assert not reopened.store.events("context.requested")
        assert len(provider.requests) == 2
    finally:
        await reopened.jobs.close()
        reopened.store.close()


async def test_ordinary_failure_returns_to_owner_but_uncertainty_wakes_monitor(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = worker(loop)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(actor, "read_file", {"path": "missing.txt"})
        assert (await done(loop.jobs, job["id"]))["status"] == "failed"
        await loop.notify_jobs()
        assert len(loop.messages.pending(actor)) == 1
        assert not loop.ready(Actor("terra-worker"))
        uncertain = loop.jobs.submit(actor, "read_file", {"path": "unsettled.txt"})
        loop.store.event(
            "job.state",
            uncertain["id"],
            {**uncertain, "status": "uncertain", "error": "Retained accepted-effect fixture"},
            key="fixture-uncertain",
        )
        await loop.notify_jobs()
        packets = loop.ready(Actor("terra-worker"))
        assert len(packets) == 2 and any(
            p["metadata"].get("attention") == "uncertain" for p in packets
        )
        assert len(loop.messages.pending(actor)) == 2
        assert not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_plain_final_delivers_once_without_preparation_or_sender_acknowledgement(tmp_path):
    body = "---\ntarget: Astra\n---\nThe checked result is ready."
    provider = Scripted({"status": "completed", "output": [final(body)]})
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    actor = worker(loop)
    loop.models.grant(1)
    loop.messages.deliver("astra", actor.scope, "Report the checked result", message_id="report")
    await loop.jobs.start()
    try:
        await loop.advance(actor, loop.ready(actor))
        (job,) = loop.jobs.states()
        assert job["name"] == "send_message" and not job["wake"]
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        await loop.notify_jobs()
        assert not loop.ready(actor) and not loop.store.events("message.draft")
        (packet,) = loop.messages.pending("astra")
        assert loop.store.read(packet["body"]).decode() == body
        loop.dispatch(actor, loop.turns(actor)[0])
        assert len(loop.messages.pending("astra")) == 1
        assert len(provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_frozen_empty_send_retains_destination_without_fabricating_a_body(tmp_path):
    provider = Scripted(
        {"status": "completed", "output": [call("send_message", {"recipient": "astra"}, "legacy")]}
    )
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    actor = worker(loop)
    path = loop.agents.path(actor) / "tools/send_message.py"
    current = (resource_directory("bundled") / "send_message.py").read_bytes()
    path.write_text('''HANDLES_MESSAGE = True
NOTIFY_ON_SUCCESS = False
INTERACTIVE = True
async def run(tool, recipient: str, additional_content: dict | None = None):
    """Legacy recipient-only call fixture."""
    return await tool.request("publish_message", recipient=recipient, attachments=[])
''')
    loop.models.grant(2)
    loop.messages.deliver("astra", actor.scope, "Return useful findings", message_id="assignment")
    await loop.advance(actor, loop.ready(actor))
    (job,) = [j for j in loop.jobs.states() if j["name"] != "explain_self"]
    path.write_bytes(current)
    await loop.jobs.start()
    try:
        state = await done(loop.jobs, job["id"])
        assert state["status"] == "completed"
        result = loop.store.json(state["result"])
        assert result["status"] == "needs_final_message" and result["draft"] == job["id"]
        assert loop.store.by_key("draft:" + job["id"])["data"]["attachments"] == []
        assert not loop.messages.pending("astra")
        await loop.notify_jobs()
        body = "---\ntarget: astra\n---\nThe checked finding."
        provider.result = {"status": "completed", "output": [final(body)]}
        await loop.advance(actor, loop.ready(actor))
        send = next(
            j for j in loop.jobs.states() if j["id"] != job["id"] and j["name"] == "send_message"
        )
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        await loop.notify_jobs()
        assert not loop.ready(actor) and len(provider.requests) == 2
        assert loop.store.read(loop.messages.pending("astra")[0]["body"]).decode() == body
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_terra_final_escalation_honors_target_without_forwarding_another_inbox(tmp_path):
    body = "---\ntarget: astra\ndisposition: deliver\n---\nA concrete decision is needed."
    provider = Scripted({"status": "completed", "output": [final(body)]})
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    actor = worker(loop)
    loop.models.grant(1)
    loop.messages.deliver("user", actor.scope, "Private assignment", message_id="original")
    loop.request_contexts()
    await loop.jobs.start()
    try:
        await loop.advance(Actor("terra-worker"), loop.ready(Actor("terra-worker")))
        (send,) = loop.jobs.states()
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        (packet,) = loop.ready(Actor("astra"))
        assert loop.store.read(packet["body"]).decode() == body
        assert packet["metadata"]["context_for"] == "astra"
        assert packet["metadata"]["requested_for"] == actor.scope
        assert packet["metadata"]["original_ids"] == []
        assert [p["id"] for p in loop.ready(actor)] == ["original"]
        assert len(provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()
