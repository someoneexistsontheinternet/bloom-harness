"""A completed model/tool is not proof that its authored message was delivered."""

import sys

import pytest

from bloom41.agents import Actor
from bloom41.cli import main
from bloom41.loop import Loop
from bloom41.outbox import HEADER
from test_delivery import done
from test_models_context import Scripted, reply
from test_urgency import prepared
from test_loop import call, final


def notices(request):
    return [
        i["content"]
        for i in request["input"]
        if i.get("role") == "developer"
        and isinstance(i.get("content"), str)
        and i["content"].startswith(HEADER)
    ]


async def test_pending_and_delivered_updates_are_retained_once_without_body_echo(tmp_path):
    body = "---\ntarget: user\n---\nA distinctive useful answer, not a receipt."
    loop = Loop(tmp_path, Scripted(reply(body)), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    await loop.jobs.start()
    try:
        turn, send = await prepared(loop)
        (pending,) = loop.outbox.outcomes(actor)
        assert pending["status"] == "pending"
        frozen = loop.context.snapshot(actor)["data"]["prefix"]
        loop.models.grant(1)
        loop.models.provider.result = reply("")
        loop.messages.deliver("user", "astra", "Please continue", message_id="followup")
        await loop.advance(actor, loop.ready(actor))
        request = loop.models.provider.requests[-1]
        (notice,) = notices(request)
        assert "pending" in notice and body not in notice
        native = loop.context.history(actor)
        assert any(i.get("content") == notice for i in native)
        assert not loop.outbox.updates(actor, native)
        assert loop.context.snapshot(actor)["data"]["prefix"] == frozen

        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        (delivered,) = loop.outbox.outcomes(actor)
        assert delivered["status"] == "delivered"
        (update,) = loop.outbox.updates(actor, native)
        assert "delivered" in update["content"] and body not in update["content"]
        assert not loop.outbox.updates(actor, native + [update])
        assert loop.outbox.audit()["complete"]
        assert len(loop.store.events("model.started")) == 2
        receipt = loop.agents.path(actor) / "outbound/receipts" / (pending["id"] + ".md")
        assert "status: delivered" in receipt.read_text()
        assert len(loop.store.events("delivery.intent")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_suppression_before_job_creation_is_visible_to_the_author(tmp_path):
    body = "---\ntarget: user\n---\nAn authored correction."

    class Stop(Scripted):
        async def generate(self, request):
            loop.messages.deliver(
                "user",
                "astra",
                "The premise changed",
                message_id="stop",
                metadata={"supersedes": {"tasks": ["question"], "reason": "The premise changed"}},
            )
            return reply(body), []

    loop = Loop(tmp_path, Stop())
    actor = Actor("astra")
    try:
        loop.models.grant(1)
        loop.messages.deliver("user", "astra", "Question", message_id="question")
        await loop.advance(actor, loop.ready(actor))
        assert not loop.jobs.states()
        (outcome,) = loop.outbox.outcomes(actor)
        assert outcome["status"] == "cancelled" and outcome["reason"] == "The premise changed"
        request, _ = loop.context.request(actor, [loop.package("stop")])
        assert "cancelled" in notices(request)[0]
        assert any(
            p.get("text") == body
            for i in request["input"]
            if i.get("role") == "assistant"
            for p in i.get("content", [])
        )
        assert not loop.messages.pending("user")
        assert loop.outbox.audit()["complete"]
    finally:
        loop.store.close()


async def test_queued_send_cancellation_materializes_a_terminal_receipt(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    try:
        turn, send = await prepared(loop)
        loop.messages.deliver(
            "user",
            "astra",
            "Stop",
            message_id="stop",
            metadata={"supersedes": {"turns": [turn["id"]], "reason": "Stop this decision"}},
        )
        await loop.jobs.pump()
        (outcome,) = loop.outbox.outcomes()
        assert outcome["status"] == "cancelled"
        assert (
            "cancelled"
            in (
                loop.agents.path("astra") / "outbound/receipts" / (outcome["id"] + ".md")
            ).read_text()
        )
        assert loop.outbox.audit()["complete"]
        assert not loop.messages.pending("user")
    finally:
        loop.store.close()


@pytest.mark.parametrize(
    "state,complete", [("failed", True), ("uncertain", False), ("completed", False)]
)
async def test_tool_settlement_without_delivery_cannot_claim_sent(tmp_path, state, complete):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    try:
        _, send = await prepared(loop)
        loop.jobs.state(send["id"], state, error="Controlled outcome")
        report = loop.outbox.audit()
        assert report["complete"] == complete
        assert report["outcomes"][0]["status"] == ("missing" if state == "completed" else state)
        request, _ = loop.context.request(Actor("astra"), [])
        assert "| delivered |" not in notices(request)[0]
        assert not loop.messages.pending("user")
    finally:
        loop.store.close()


async def test_delivered_message_survives_restart_before_tool_settlement(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    actor = Actor("astra")
    turn, send = await prepared(loop)
    first = await loop.delivery.publish_message(actor, send, {"recipient": "user"})
    loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    try:
        (outcome,) = reopened.outbox.outcomes()
        receipt = reopened.agents.path(actor) / "outbound/receipts" / (outcome["id"] + ".md")
        receipt.unlink()  # Simulate interrupted derived-file materialization.
        reopened.outbox.recover()
        assert "status: delivered" in receipt.read_text()
        repeated = await reopened.delivery.publish_message(actor, send, {"recipient": "user"})
        assert first == repeated
        assert len(reopened.messages.pending("user")) == 1
        assert len(reopened.store.events("message.delivered", first["id"])) == 1
        assert reopened.outbox.audit()["complete"]
        assert len(reopened.store.events("model.started")) == 1
    finally:
        reopened.store.close()


async def test_missing_delivery_wakes_once_as_failure_without_replaying_the_tool(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    try:
        _, send = await prepared(loop)
        loop.jobs.state(send["id"], "completed", result=loop.store.put({"status": "done"}))
        await loop.notify_jobs()
        await loop.notify_jobs()
        failures = [
            p for p in loop.messages.pending("astra") if p["metadata"].get("delivery_failure")
        ]
        assert len(failures) == 1 and failures[0]["metadata"]["urgent"]
        assert loop.outbox.outcomes()[0]["status"] == "failed"
        assert not loop.outbox.audit()["all_delivered"]
        assert len(loop.store.events("model.started")) == 1
        assert not loop.messages.pending("user")
    finally:
        loop.store.close()


async def test_audit_does_not_certify_legacy_turns_without_coverage(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    try:
        turn, _ = await prepared(loop)
        legacy = {k: v for k, v in turn.items() if k != "delivery_receipts"}
        loop.save_turn({**legacy, "id": "legacy"})
        report = loop.outbox.audit()
        assert report["legacy_authored_turns"] == ["legacy"]
        assert not report["complete"] and not report["all_delivered"]
    finally:
        loop.store.close()


async def test_each_recipient_has_an_independent_outcome(tmp_path):
    body = "The same final body for the user and lead."
    output = [
        call(
            "explain_self",
            {
                "explanation": "Send the ready answer and its independent review copy.",
                "tools_calling": [
                    {"name": "send_message", "arguments": {"recipient": "user"}},
                    {"name": "send_message", "arguments": {"recipient": "lead"}},
                ],
            },
            "why",
        ),
        final(body),
    ]
    loop = Loop(
        tmp_path,
        Scripted({"status": "completed", "output": output}),
        trusted_tools=sys.platform != "darwin",
    )
    loop.agents.create("lead", "sol", "Investigate", principal=Actor("astra"))
    await loop.jobs.start()
    try:
        await prepared(loop)
        sends = {
            j["arguments"]["recipient"]: j
            for j in loop.jobs.states()
            if j["name"] == "send_message"
        }
        loop.jobs.state(sends["lead"]["id"], "failed", error="Controlled review-copy failure")
        assert (await done(loop.jobs, sends["user"]["id"]))["status"] == "completed"
        states = {r["recipient"]: r["status"] for r in loop.outbox.outcomes()}
        assert states == {"user": "delivered", "lead": "failed"}
        assert loop.store.read(loop.messages.pending("user")[0]["body"]).decode() == body
        assert not loop.messages.pending("lead")
        assert loop.outbox.audit()["complete"]
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_explicit_failed_send_does_not_fall_back_to_the_user(tmp_path):
    response = {
        "status": "completed",
        "output": [
            call("send_message", {"recipient": "../invalid"}, "send"),
            final("A peer report."),
        ],
    }
    loop = Loop(tmp_path, Scripted(response))
    try:
        await prepared(loop)
        assert not [j for j in loop.jobs.states() if j["name"] == "send_message"]
        assert not loop.messages.pending("user")
        assert loop.outbox.audit()["outcomes"][0]["status"] == "failed"
    finally:
        loop.store.close()


async def test_receipts_are_private_to_the_author_and_old_closed_rows_do_not_reexpand(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    actor = Actor("astra")
    try:
        _, send = await prepared(loop)
        await loop.delivery.publish_message(actor, send, {"recipient": "user"})
        (outcome,) = loop.outbox.outcomes(actor)
        assert not loop.outbox.updates(actor, [], after=outcome["version"])
        loop.agents.create("lead", "sol", "Investigate", principal=actor)
        request, _ = loop.context.request(Actor("lead"), [])
        assert not notices(request)
        assert not loop.outbox.outcomes(Actor("lead"))
    finally:
        loop.store.close()


async def test_custom_message_tool_resolves_its_recipient_before_publication(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    (loop.agents.path(actor) / "tools/relay.py").write_text(
        "HANDLES_MESSAGE = True\n"
        "async def run(tool):\n"
        '    """Forward this final through the authenticated message API."""\n'
        '    return await tool.request("publish_message", recipient="user", attachments=[])\n'
    )
    loop.models.provider.result = {
        "status": "completed",
        "output": [call("relay", {}, "relay"), final("A custom tool's final body.")],
    }
    await loop.jobs.start()
    try:
        await prepared(loop)
        (pending,) = loop.outbox.outcomes()
        assert pending["recipient"] is None and pending["status"] == "pending"
        job = next(j for j in loop.jobs.states() if j["name"] == "relay")
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        (sent,) = loop.outbox.outcomes()
        assert sent["recipient"] == "user" and sent["status"] == "delivered"
        assert loop.outbox.audit()["all_delivered"]
        assert len(loop.store.events("delivery.intent")) == 1
        assert len(loop.store.events("delivery.resolved")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_audit_detects_an_authored_turn_without_intention_and_cli_is_read_only(
    tmp_path, monkeypatch, capsys
):
    loop = Loop(tmp_path, Scripted(reply("Ready")))
    turn, _ = await prepared(loop)
    loop.save_turn({**turn, "id": "untracked", "status": "completed"})
    assert loop.outbox.audit()["untracked_authored_turns"][0]["turn"] == "untracked"
    before = len(loop.store.events("model.started"))
    loop.store.close()
    monkeypatch.setattr(sys, "argv", ["bloom41", "--root", str(tmp_path), "deliveries", "--audit"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2 and "untracked" in capsys.readouterr().out
    reopened = Loop(tmp_path, Scripted())
    try:
        assert len(reopened.store.events("model.started")) == before
    finally:
        reopened.store.close()
