from bloom41.agents import Actor
from bloom41.loop import Loop
from test_models_context import Scripted


def assign(loop, sender, actor, ident, origin=None):
    loop.messages.deliver(
        sender,
        actor.scope,
        "Instruction " + ident,
        message_id=ident,
        metadata={"origin": origin} if origin else {},
    )
    return loop.package(ident), None


def test_old_answer_does_not_hide_a_new_request_or_its_requested_peer_reply(tmp_path):
    loop = Loop(tmp_path, Scripted())
    astra = Actor("astra")
    loop.agents.create("lead", "sol", "Research", principal=astra)
    try:
        assign(loop, "user", astra, "old")
        loop.messages.deliver(
            "astra",
            "user",
            "Earlier answer",
            message_id="answer",
            metadata={"origin": "old", "answer": True},
        )
        assign(loop, "user", astra, "new")
        loop.messages.deliver(
            "astra",
            "lead",
            "Please return the saved account",
            message_id="request",
            metadata={"origin": "new"},
        )
        loop.messages.deliver(
            "lead",
            "astra",
            "Facts unchanged; here is the requested account",
            message_id="reply",
            metadata={"origin": "new"},
        )
        snapshot = loop.inbox.snapshot(astra, [loop.package("reply")], [])
        current = snapshot["current_request"]
        assert current["origin"] == "new"
        assert current["original_request"]["body"] == "Instruction new"
        assert current["latest_instruction"]["id"] == "new"
        assert current["latest_sent_message"]["body"] == "Please return the saved account"
        assert current["user_answer_after_instruction"] is False
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_same_task_refinement_is_distinct_from_an_earlier_delivered_answer(tmp_path):
    loop = Loop(tmp_path, Scripted())
    astra = Actor("astra")
    try:
        assign(loop, "user", astra, "question")
        loop.messages.deliver(
            "astra",
            "user",
            "Original answer",
            message_id="answer",
            metadata={"origin": "question", "answer": True},
        )
        assert (
            loop.inbox.current_request(astra, [loop.package("question")])[
                "user_answer_after_instruction"
            ]
            is True
        )
        refinement, _ = assign(loop, "user", astra, "followup", "question")
        current = loop.inbox.current_request(astra, [refinement])
        assert current["origin"] == "question"
        assert current["latest_instruction"]["id"] == "followup"
        assert current["user_answer_after_instruction"] is False
    finally:
        loop.store.close()


def test_specialist_review_labels_original_user_and_actual_owner_assignment(tmp_path):
    loop = Loop(tmp_path, Scripted())
    astra, lead = Actor("astra"), Actor("lead")
    loop.agents.create("lead", "sol", "Investigate", principal=astra)
    try:
        assign(loop, "user", astra, "question")
        packet, _ = assign(loop, "astra", lead, "assignment", "question")
        current = loop.inbox.current_request(lead, [packet])
        assert current["original_request"]["recipient"] == "astra"
        assert current["latest_instruction"]["recipient"] == "lead"
        assert current["latest_instruction"]["body"] == "Instruction assignment"
        # The persisted view is frozen even when later instructions arrive.
        loop.inbox.prepare(lead)
        request = loop.store.events("inbox.requested")[-1]["data"]
        before = loop.store.read(request["snapshot"])
        assign(loop, "user", astra, "later")
        assert loop.store.read(request["snapshot"]) == before
    finally:
        loop.store.close()


def test_timing_context_does_not_change_existing_origin_selection(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        assign(loop, "user", actor, "old")
        assign(loop, "user", actor, "new")
        packet, _ = assign(loop, "peer", actor, "late-report", "old")
        selected = loop.agents.task_origin(actor, [packet])
        before = len(loop.store.events())
        loop.inbox.current_request(actor, [packet])
        assert loop.agents.task_origin(actor, [packet]) == selected
        assert len(loop.store.events()) == before
    finally:
        loop.store.close()
