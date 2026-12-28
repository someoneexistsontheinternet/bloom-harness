import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.inbox import bypass
from bloom41.loop import Loop
from bloom41 import turn_notes
from test_board import drive
from test_loop import call, final
from test_models_context import Scripted


def message(
    body,
    target="user",
    note="The supplied evidence supports this conclusion; the remaining alternative is still untested.",
):
    return f"---\ntarget: {target}\nexplain_self: |\n  {note}\n---\n{body}"


async def test_message_note_and_body_share_one_response_without_a_tool_note_turn(tmp_path):
    loop = Loop(tmp_path, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    actor = Actor("astra")
    try:
        loop.messages.deliver("user", actor.scope, "Explain the observation", message_id="question")
        body = message("A is supported; B remains uncertain.")
        turn, jobs = await drive(loop, actor, [final(body)])
        assert len(loop.store.events("model.started")) == 1
        assert [j["name"] for j, _ in jobs] == ["send_message"]
        note = loop.store.by_key("turn-explained:" + turn["id"])["data"]
        assert note["format"] == "message-header" and loop.store.json(note["actions"]) == []
        assert "remaining alternative" in loop.store.read(note["explanation"]).decode()
        packet = loop.messages.pending("user")[0]
        assert loop.store.read(packet["body"]).decode() == body
        assert loop.outbox.audit()["all_delivered"]
        assert not loop.store.events("turn.explanation_rejected")
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize(
    "bad",
    [
        "A ready answer without its note.",
        "---\ntarget: user\nexplain_self: I will send an answer.\n---\n",
    ],
)
async def test_missing_note_or_note_only_is_retained_and_repaired_without_duplicate_delivery(
    tmp_path, bad
):
    loop = Loop(tmp_path, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    actor = Actor("astra")
    try:
        loop.messages.deliver("user", actor.scope, "Explain the observation", message_id="question")
        first, _ = await drive(loop, actor, [final(bad)])
        assert not loop.messages.pending("user")
        assert loop.store.read(first["final"]).decode() == bad
        assert loop.outbox.outcomes(actor)[0]["status"] == "failed"
        repairs = [p for p in loop.ready(actor) if p["metadata"].get("explanation_repair")]
        assert repairs and all(bypass(p) for p in repairs)
        await drive(loop, actor, [final(message("The corrected answer."))])
        assert len(loop.messages.pending("user")) == 1
        assert len(loop.store.events("model.started")) == 2
        assert loop.outbox.audit()["complete"]  # original rejection stays explicit
        assert [o["status"] for o in loop.outbox.outcomes(actor)] == ["failed", "delivered"]
        await drive(loop, actor, [])
        assert not loop.ready(actor)  # empty parking creates no repair loop
    finally:
        await loop.jobs.close()
        loop.store.close()


async def framed_fork(loop):
    owner = Actor("astra")
    loop.messages.deliver(
        "user",
        owner.scope,
        "Explain both observations, not just the easy one.",
        message_id="question",
    )
    framing, _ = await drive(
        loop,
        owner,
        [
            call(
                "edit_file",
                {
                    "path": "work/plan.md",
                    "text": "Explain A and B; test important alternatives.",
                },
                "frame",
            )
        ],
    )
    current, jobs = await drive(
        loop,
        owner,
        [
            call(
                "fork_self",
                {
                    "question": "Review the current A-only account against the original question. B remains unexplained. Read the saved work if useful and return the most useful challenge.",
                    "checkpoint_turn": framing["id"],
                    "include_response": True,
                    "terra": False,
                },
                "review",
            )
        ],
    )
    result = next(v for j, v in jobs if j["name"] == "fork_self")
    return owner, Actor(owner.agent, result["branch"]), framing, current


async def test_astra_checkpoint_review_returns_note_and_assessment_before_retirement(tmp_path):
    loop = Loop(tmp_path, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, reviewer, framing, _ = await framed_fork(loop)
        assert not loop.agents.has_terra(reviewer)
        branch = loop.store.latest("branch.created", reviewer.scope)["data"]
        assert branch["report_expected"] and not loop.agents.can_audit(reviewer)
        first, _ = await drive(
            loop, reviewer, [call("finish_branch", {"reason": "Check ready"}, "finish")]
        )
        assert not loop.agents.retired(reviewer)
        assert any(p["metadata"].get("board_repair") and bypass(p) for p in loop.ready(reviewer))
        a, b = (loop.store.json(t["request"]) for t in (framing, first))
        assert a["instructions"] == b["instructions"] and a["tools"] == b["tools"]
        assert b["input"][: len(a["input"])] == a["input"]
        # A missed note must not retire the fork or lose the assessment silently.
        await drive(loop, reviewer, [final("The unexplained observation needs another framing.")])
        assert not loop.agents.retired(reviewer)
        assessment = message("The unexplained observation needs another framing.", owner.scope)
        await drive(loop, reviewer, [final(assessment)])
        assert loop.agents.retired(reviewer)
        packet = next(p for p in loop.ready(owner) if p["sender"] == reviewer.scope)
        assert packet["metadata"]["checkpoint_review"] == reviewer.scope and bypass(packet)
        current, _ = await drive(loop, owner, [])
        assert json.dumps(assessment)[1:-1] in json.dumps(
            loop.store.json(current["request"])["input"]
        )
        assert sum(j["name"] == "edit_file" for j in loop.jobs.states()) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_failed_historical_check_notifies_parent_without_replaying_purchase(tmp_path):
    loop = Loop(tmp_path, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, reviewer, _, _ = await framed_fork(loop)

        async def fail(request):
            raise RuntimeError("Controlled failure; no remote inference")

        loop.models.provider.generate = fail
        loop.models.grant(1)
        before = len(loop.store.events("model.started"))
        await loop.advance(reviewer, loop.ready(reviewer))
        assert len(loop.store.events("model.started")) == before + 1
        notices = [p for p in loop.ready(owner) if p["metadata"].get("review_failure")]
        assert len(notices) == 1 and bypass(notices[0])
        assert loop.turns(reviewer)[-1]["status"] == "blocked"
        assert not loop.agents.retired(reviewer)
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_message_note_policy_is_explicit_and_old_workspaces_keep_their_contract(tmp_path):
    old = Loop(tmp_path / "old", Scripted())
    try:
        turn_notes.configure(old.store, "cli-default")
        assert not turn_notes.message_notes_required(old.store, "astra")
        with pytest.raises(ValueError):
            turn_notes.configure(old.store, "astra")
    finally:
        old.store.close()
    fresh = Loop(tmp_path / "fresh", Scripted(), message_notes="cli-default")
    try:
        assert turn_notes.message_notes_required(fresh.store, "astra")
        assert not turn_notes.message_notes_required(fresh.store, "sol")
        assert not turn_notes.message_notes_required(fresh.store, "terra")
    finally:
        fresh.store.close()


async def test_reviewed_submission_survives_an_intervening_read_and_missing_note_repair(tmp_path):
    from test_board import setup

    loop = Loop(tmp_path, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        _, jobs = await drive(
            loop,
            worker,
            [
                call(
                    "consult_task",
                    {
                        "task_id": card["id"],
                        "question": "A is supported, B is still open. Check the scope.",
                    },
                    "consult",
                )
            ],
        )
        consultation = next(v for j, v in jobs if j["name"] == "consult_task")
        plan = loop.board.consult_row(consultation["consultation_id"])["data"]
        reviewer = Actor(owner.agent, plan["branch"])
        original = message("A holds; B remains untested.", worker.scope)
        await drive(loop, reviewer, [final(original)])
        await drive(loop, worker, [call("submit_task", {"task_id": card["id"]}, "prepare")])
        path = loop.agents.path(worker) / "work/last-check.txt"
        path.write_text("The final check supports A.")
        await drive(loop, worker, [call("read_file", {"path": "work/last-check.txt"}, "read")])
        await drive(loop, worker, [final("Ready report, but its public note was omitted.")])
        assert not loop.store.events("board.submitted")
        loop.store.sync(rebuild=True)
        await drive(
            loop, worker, [final(message("Final report: A holds and B is open.", owner.scope))]
        )
        card = loop.board.cards(owner.agent)[0]
        assert card["status"] == "submitted"
        packet = loop.store.by_key("message-prepare:" + card["submission"]["message"])["data"]
        assert any(
            loop.store.read(a["source"]).decode(errors="replace") == original
            for a in packet["attachments"]
        )
        assert len(loop.store.events("board.submitted")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()
