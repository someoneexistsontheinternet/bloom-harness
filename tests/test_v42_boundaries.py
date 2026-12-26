from bloom41 import turn_notes
from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.store import encoded
from test_inbox_request_context import assign
from test_loop import call, final
from test_models_context import Scripted
from test_turn_provenance import note


def test_pending_old_task_gets_its_own_instruction_without_changing_focus(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        assign(loop, "user", actor, "old")
        assign(loop, "user", actor, "new")
        packet, _ = assign(loop, "peer", actor, "late", "old")
        context = loop.inbox.current_request(actor, [packet])
        assert context["origin"] == "old"
        assert context["original_request"]["body"] == "Instruction old"
        newer = loop.inbox.current_request(actor, [packet, loop.package("new")])
        assert newer["origin"] == "new"
    finally:
        loop.store.close()


def test_astra_answer_does_not_satisfy_a_specialist_instruction(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("lead")
    loop.agents.create("lead", "sol", "Research", principal=Actor("astra"))
    try:
        assign(loop, "user", Actor("astra"), "question")
        packet, _ = assign(loop, "astra", actor, "assignment", "question")
        loop.messages.deliver(
            "astra",
            "user",
            "Answer",
            message_id="answer",
            metadata={"origin": "question", "answer": True},
        )
        assert loop.inbox.current_request(actor, [packet])["user_answer_after_instruction"] is None
    finally:
        loop.store.close()


async def test_second_unparseable_send_retains_its_own_failed_intention(tmp_path):
    response = {
        "status": "completed",
        "output": [
            call("send_message", {"recipient": "user", "attachments": {}}, "first"),
            call("send_message", {"attachments": {}}, "second"),
            final("A substantive body for both intended sends."),
        ],
    }
    loop = Loop(tmp_path, Scripted(response))
    try:
        loop.models.grant(1)
        loop.messages.deliver("user", "astra", "Send", message_id="question")
        await loop.advance(Actor("astra"), loop.ready(Actor("astra")))
        outcomes = loop.outbox.outcomes()
        assert len(outcomes) == 2
        assert [(x["recipient"], x["status"]) for x in outcomes] == [
            ("user", "pending"),
            (None, "failed"),
        ]
        assert outcomes[0]["job"] != outcomes[1]["job"]
    finally:
        loop.store.close()


async def test_explanation_receipt_exposes_its_checkpoint_and_request_ref_reuses_bytes(tmp_path):
    loop = Loop(tmp_path, Scripted({"status": "completed", "output": [note(wait=True)]}))
    actor = Actor("astra")
    try:
        loop.models.grant(1)
        loop.messages.deliver("user", "astra", "Wait", message_id="question")
        await loop.advance(actor, loop.ready(actor))
        job = next(j for j in loop.jobs.states() if j["name"] == "explain_self")
        result = turn_notes.acknowledge(loop.store, actor, job, job["arguments"])
        assert result["turn"] == job["turn"]
        body, _, ref = loop.context.request(actor, [], with_source=True)
        assert loop.store.read(ref) == encoded(body)
        assert loop.context.request_view(ref)["request"] == ref
    finally:
        loop.store.close()
