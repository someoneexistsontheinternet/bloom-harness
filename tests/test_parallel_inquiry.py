"""Concurrent findings can be reviewed without silently approving changed answers."""

import sys

import pytest

from bloom41.agents import Actor
from bloom41.answer_reviews import content
from bloom41.loop import Loop
from bloom41.task_reviews import TaskReviews
from bloom41.tool_sync import sync_tools
from test_answer_reviews import (
    DRAFT,
    assess,
    close,
    findings,
    message,
    propose,
    publish,
    setup,
    step,
)
from test_loop import call, final
from test_models_context import Scripted
from test_tool_sync import legacy


async def update(loop, text, *, draft=None, action="agree", allow_failure=False):
    (loop.agents.path(Actor("lead")) / "work/findings.md").write_text(text)
    header = "findings: work/findings.md\n"
    if draft:
        header += f"answer_review: {{action: {action}, draft: {draft}}}\n"
    return await step(
        loop,
        Actor("lead"),
        [
            final(
                message("astra", "The new check supports the existing qualification.", extra=header)
            )
        ],
        allow_failure=allow_failure,
    )


@pytest.mark.parametrize("restart", [False, True])
async def test_same_candidate_assessed_with_new_snapshot_and_exact_delivery(tmp_path, restart):
    loop = await setup(tmp_path)
    try:
        ident, authored = await propose(loop)
        before = findings(loop)
        await update(
            loop, "Cost and repair unchanged. The warranty inquiry found no new terms.", draft=ident
        )
        draft = loop.answer_reviews.draft(ident)
        verdict = loop.answer_reviews.verdict(draft)
        assert findings(loop) != before
        assert (
            verdict["data"]["findings"]
            == loop.answer_reviews.findings("question", "lead")["data"]["source"]
        )
        assert verdict["data"]["findings"] != draft["data"]["findings"]
        if restart:
            await close(loop)
            loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
            loop.store.sync(rebuild=True)
            await loop.jobs.start()
        await publish(loop, ident)
        packet = loop.messages.pending("user")[0]
        assert content(loop.store.read(packet["body"]).decode()) == DRAFT
        assert packet["metadata"]["authored_turn"] == authored["id"]
        assert len(loop.store.events("answer.proposed")) == 1
        assert not loop.answer_reviews.pending()
        assert loop.outbox.audit()["complete"]
    finally:
        await close(loop)


async def test_later_findings_invalidate_agreement_not_candidate(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        await update(loop, "The repairability check confirms the original distinction.")
        assert loop.answer_reviews.pending()[0]["status"] == "findings_updated"
        assert loop.answer_reviews.pending()[0]["actor"] == "lead"
        _, jobs = await publish(loop, ident, allow_failure=True)
        assert any("reassess this candidate" in (j.get("error") or "") for j, _ in jobs)
        assert not loop.messages.pending("user")
        await assess(loop, ident, allow_failure=True)
        assert len(loop.store.events("answer.assessed")) == 1
        await update(
            loop, "The repairability check confirms the original distinction.", draft=ident
        )
        await publish(loop, ident)
        assert len(loop.store.events("answer.proposed")) == 1
        assert len(loop.store.events("answer.assessed")) == 2
        assert len(loop.messages.pending("user")) == 1
    finally:
        await close(loop)


async def test_material_change_revises_text_while_other_messages_continue(tmp_path):
    loop = await setup(tmp_path)
    try:
        first, _ = await propose(loop)
        await update(
            loop, "Warranty excludes the user's intended use.", draft=first, action="revise"
        )
        await step(
            loop,
            Actor("lead"),
            [final(message("astra", "I am checking repair lead times independently."))],
        )
        await step(
            loop,
            Actor("astra"),
            [
                final(
                    message(
                        "lead",
                        "Check whether that changes downtime; I will correct the warranty claim.",
                    )
                )
            ],
        )
        revised = (
            "Option A costs less; B is repairable, but its warranty excludes your intended use.\n"
        )
        second, _ = await propose(loop, revised)
        await assess(loop, second)
        await publish(loop, second)
        assert (
            content(loop.store.read(loop.messages.pending("user")[0]["body"]).decode()) == revised
        )
        assert first != second
    finally:
        await close(loop)


def concurrent_finding(loop, text):
    """A previously launched handoff finishes during another model request."""
    source = loop.store.put(text, "text/markdown")
    packet = loop.messages.deliver(
        "lead",
        "astra",
        text,
        message_id="concurrent-findings",
        metadata={"origin": "question", "answer_findings": loop.store.reference(source)},
    )
    loop.store.event(
        "answer.findings",
        "question",
        {"lead": "lead", "source": source, "message": packet["id"]},
        key="concurrent-findings",
    )
    return source


async def test_new_findings_during_drafting_do_not_require_rewriting_same_body(tmp_path):
    loop = await setup(tmp_path)
    original = loop.models.provider.generate
    try:

        async def arrival(request):
            concurrent_finding(loop, "Another thread confirmed the original repairability finding.")
            return await original(request)

        loop.models.provider.generate = arrival
        ident, _ = await propose(loop)
        loop.models.provider.generate = original
        # The consumed old snapshot can seed a draft, but cannot approve the new facts.
        await assess(loop, ident, allow_failure=True)
        assert not loop.store.events("answer.assessed")
        await update(
            loop, "Another thread confirmed the original repairability finding.", draft=ident
        )
        await publish(loop, ident)
        assert len(loop.store.events("answer.proposed")) == 1
    finally:
        await close(loop)


async def test_update_during_assessment_cannot_be_overwritten_by_stale_basis(tmp_path):
    loop = await setup(tmp_path)
    original = loop.models.provider.generate
    try:
        ident, _ = await propose(loop)

        async def arrival(request):
            concurrent_finding(loop, "A completed handoff changes the warranty evidence.")
            return await original(request)

        loop.models.provider.generate = arrival
        _, jobs = await update(
            loop, "An older in-flight assessment.", draft=ident, allow_failure=True
        )
        loop.models.provider.generate = original
        assert any("advanced while" in (j.get("error") or "") for j, _ in jobs)
        assert not loop.store.events("answer.assessed")
        assert (
            loop.store.read(loop.answer_reviews.findings("question", "lead")["data"]["source"])
            .decode()
            .startswith("A completed handoff")
        )
    finally:
        await close(loop)


async def test_repeated_identical_findings_do_not_force_duplicate_consumption(tmp_path):
    loop = await setup(tmp_path)
    original = loop.models.provider.generate
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        source = loop.answer_reviews.findings("question", "lead")["data"]["source"]

        async def arrival(request):
            concurrent_finding(loop, loop.store.read(source).decode())
            return await original(request)

        loop.models.provider.generate = arrival
        await publish(loop, ident)
        loop.models.provider.generate = original
        assert len(loop.messages.pending("user")) == 1
        assert len(loop.store.events("answer.assessed")) == 1
    finally:
        await close(loop)


async def test_stale_review_reminders_are_bounded_per_findings_generation(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        for n in range(2):
            await update(loop, f"Further evidence revision {n}; no assessment yet.")
            loop.recover_answer_reviews()
            checks = [
                p for p in loop.messages.pending("lead") if p["id"].startswith("answer_check_")
            ]
            assert len(checks) == 1
            assert "same candidate" in loop.store.read(checks[0]["body"]).decode()
            await step(loop, Actor("lead"), [])
            loop.recover_answer_reviews()
            assert not [
                p for p in loop.messages.pending("lead") if p["id"].startswith("answer_check_")
            ]
        assert not loop.messages.pending("user")
    finally:
        await close(loop)


@pytest.mark.parametrize("owner", ["astra", "lead"])
async def test_historical_review_receives_exact_known_answer_without_prefix_change(tmp_path, owner):
    loop = await setup(tmp_path)
    actor = Actor(owner)
    try:
        defined, _ = await step(
            loop,
            actor,
            [
                call(
                    "edit_file",
                    {
                        "path": "memory/L1/question.md",
                        "text": "# Comparison\nExplain cost, repair and warranty.",
                    },
                    "define",
                )
            ],
        )
        ident, _ = await propose(loop)
        await assess(loop, ident)
        await publish(loop, ident)
        args = {
            "path": "memory/L1/question.md",
            "proposed_text": "# Comparison\nDelivered comparison; warranty remains uncertain.",
            "reason": "Check coverage of the original question.",
            "task_status": "completed",
        }
        _, jobs = await step(loop, actor, [call("review_task", args, "review")])
        result = next(value for job, value in jobs if job["name"] == "review_task")
        plan = TaskReviews(loop.store).resolve(result["review_id"])["data"]
        assert len(plan["answer_evidence"]) == 1
        packet = plan["answer_evidence"][0]
        assert packet["message"] == "final_" + ident
        assert content(loop.store.read(packet["body"]).decode()) == DRAFT
        assignment = loop.store.read(plan["assignment"]).decode()
        assert DRAFT in assignment and f"receipt #{packet['receipt']}" in assignment
        worker = Actor(owner, result["branch"])
        await step(loop, worker, [])
        request = loop.store.json(loop.turns(worker)[-1]["request"])
        seed = loop.store.json(defined["request"])
        assert request["instructions"] == seed["instructions"]
        assert request["tools"] == seed["tools"]
        assert request["input"][: len(seed["input"])] == seed["input"]
        assert any(
            DRAFT in block.get("text", "")
            for item in request["input"]
            if isinstance(item.get("content"), list)
            for block in item["content"]
        )
    finally:
        await close(loop)


async def test_answer_packet_respects_task_and_actual_owner_visibility(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        await publish(loop, ident)
        reviews = TaskReviews(loop.store)
        turn = loop.turns(Actor("lead"))[-1]
        assert not reviews.answer_evidence(Actor("lead"), "another-task", turn)
        assert not reviews.answer_evidence(Actor("another-owner"), "question", {"input_ids": []})
        loop.messages.deliver(
            "astra",
            "user",
            "A later material correction.",
            message_id="correction",
            metadata={"origin": "question"},
        )
        assert len(reviews.answer_evidence(Actor("lead"), "question", turn)) == 1
        assert (
            len(reviews.answer_evidence(Actor("astra"), "question", loop.turns(Actor("astra"))[-1]))
            == 2
        )
        loop.messages.deliver(
            "astra",
            "lead",
            "A later material correction.",
            message_id="copy",
            metadata={"origin": "question"},
        )
        assert len(reviews.answer_evidence(Actor("lead"), "question", turn)) == 1
        turn, _ = await step(loop, Actor("lead"), [])
        assert len(reviews.answer_evidence(Actor("lead"), "question", turn)) == 2
    finally:
        await close(loop)


async def test_explicit_adoption_does_not_change_old_candidate_semantics(tmp_path, monkeypatch):
    loop = await setup(tmp_path, legacy=True)
    try:
        old, _ = await propose(loop)
        assert not loop.answer_reviews.review_updates()
        legacy(loop, monkeypatch)
        await loop.jobs.close()
        sync_tools(loop.store, "astra", update_instructions=True, dry_run=True)
        assert not loop.answer_reviews.review_updates()
        sync_tools(loop.store, "astra")
        assert not loop.answer_reviews.review_updates()
        sync_tools(loop.store, "astra", update_instructions=True)
        assert loop.answer_reviews.review_updates()
        assert not loop.answer_reviews.draft(old)["data"].get("review_updates")
        await loop.jobs.start()
        await update(loop, "New source work.", draft=old, allow_failure=True)
        assert not loop.store.events("answer.assessed")
        await update(loop, "New source work.")
        new, _ = await propose(loop)
        assert loop.answer_reviews.draft(new)["data"]["review_updates"]
        await update(loop, "Another supporting check; same answer.", draft=new)
        await publish(loop, new)
        assert len(loop.messages.pending("user")) == 1
    finally:
        await close(loop)
