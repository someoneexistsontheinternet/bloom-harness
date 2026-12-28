"""A delivered answer keeps shared findings and real follow-up ownership available."""

import json
import sys

from bloom41.agents import Actor
from bloom41.answer_reviews import FOLLOW_THROUGH
from bloom41.loop import Loop
from bloom41.store import Store
from test_answer_reviews import assess, close, message, propose, publish, setup, step
from test_loop import call, final
from test_models_context import Scripted


async def test_published_answer_retains_open_work_and_later_evidence_reaches_user(tmp_path):
    loop = await setup(tmp_path)
    lead = Actor("lead")
    try:
        _, created = await step(
            loop,
            lead,
            [
                call(
                    "create_task",
                    {
                        "title": "Warranty coverage",
                        "question": "Does the warranty cover the intended use?",
                        "expectations": "Find the applicable exclusion or establish coverage",
                        "launch": True,
                    },
                    "warranty",
                ),
                call(
                    "create_task",
                    {
                        "title": "Optional finish",
                        "question": "Which finish is available?",
                        "launch": False,
                    },
                    "finish",
                ),
            ],
        )
        cards = loop.board.cards(lead.agent)
        running = next(c for c in cards if c["status"] == "running")
        backlog = next(c for c in cards if c["status"] == "backlog")
        worker = Actor(lead.agent, running["worker"])
        loop.store.event(
            "board.task",
            "other-card",
            {
                **running,
                "id": "other-card",
                "origin": "different-task",
                "question": "OTHER_TASK_SENTINEL",
            },
            key="other-task-fixture",
        )
        assert loop.messages.pending(worker.scope)  # A real queued assignment, not a plan entry.
        (loop.agents.path(lead) / "memory/entities/private.md").write_text(
            "PRIVATE_PROFILE_SENTINEL"
        )
        draft, _ = await propose(loop)
        await assess(loop, draft)
        await publish(loop, draft)
        loop.answer_reviews.follow_through()
        first_check = loop.store.events("answer.follow_through")
        assert len(first_check) == 1
        request, _ = loop.context.request(Actor("astra"), loop.ready(Actor("astra")))
        raw = json.dumps(request["input"])
        assert "Shared findings retained for inquiry question" in raw
        assert "Warranty: uncertain" in raw
        assert running["id"] in raw and "Does the warranty cover the intended use?" in raw
        assert "input awaiting worker" in raw
        assert backlog["id"] in raw and "not launched" in raw
        assert "PRIVATE_PROFILE_SENTINEL" not in raw
        assert "OTHER_TASK_SENTINEL" not in raw
        assert not loop.answer_reviews.inquiry_updates(Actor("astra"), request["input"], "question")
        assert not loop.answer_reviews.pending()  # Agreement was about the answer.
        assert loop.board.card(running["id"], lead)["status"] == "running"

        # An approved context replacement can omit bulk report history. Open work
        # and the shared findings must be reconstructed at the next input anyway.
        snap = loop.context.snapshot(Actor("astra"))["data"]
        identity = loop.store.json(snap["prefix"])[0]
        history = loop.store.latest("history.appended", "astra")
        loop.store.event(
            "context.snapshot",
            "astra",
            {
                **snap,
                "prefix": loop.store.put_payload([identity]),
                "through": history["seq"],
                "approval": "fixture-approved-replacement",
            },
            key="fixture-context-replacement",
        )
        request, _ = loop.context.request(Actor("astra"), loop.ready(Actor("astra")))
        assert "Does the warranty cover the intended use?" in json.dumps(request["input"])
        assert "Warranty: uncertain" in json.dumps(request["input"])

        await close(loop)
        loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
        await loop.jobs.start()
        loop.answer_reviews.follow_through()
        assert len(loop.store.events("answer.follow_through")) == 1
        # Review is substantive work even if its first result is a focused question.
        await step(
            loop,
            Actor("astra"),
            [
                final(
                    message(
                        "lead",
                        "The current answer is useful, but the warranty exclusion still needs your investigation.",
                    )
                )
            ],
        )
        fixture = loop.agents.path(worker) / "work/terms.txt"
        fixture.write_text("Fixture manufacturer terms: the intended commercial use is excluded.\n")
        _, reads = await step(
            loop, worker, [call("read_file", {"path": "terms.txt"}, "read-terms")]
        )
        assert any(value and "commercial use is excluded" in str(value) for _, value in reads)
        await step(
            loop,
            worker,
            [
                final(
                    message(
                        "lead", "The saved manufacturer terms exclude the intended commercial use."
                    )
                )
            ],
        )
        (loop.agents.path(lead) / "work/findings.md").write_text(
            "# Findings\nCost and repairability remain supported. Warranty excludes the intended commercial use; revise the suitability qualification.\n"
        )
        await step(
            loop,
            lead,
            [
                final(
                    message(
                        "astra",
                        "The warranty investigation changes the suitability assessment.",
                        extra="findings: work/findings.md\n",
                    )
                )
            ],
        )
        request, _ = loop.context.request(Actor("astra"), loop.ready(Actor("astra")))
        assert "Warranty excludes the intended commercial use" in json.dumps(request["input"])
        await step(
            loop,
            Actor("astra"),
            [
                final(
                    message(
                        "user",
                        "A correction: the manufacturer terms exclude your intended use, so the warranty does not support the earlier suitability assumption.",
                    )
                )
            ],
        )
        assert len(loop.messages.pending("user")) == 2
        loop.answer_reviews.follow_through()
        assert len(loop.store.events("answer.follow_through")) == 1
        assert loop.board.card(running["id"], lead)["status"] == "running"
        assert loop.board.card(backlog["id"], lead)["status"] == "backlog"
    finally:
        await close(loop)


async def test_loop_requests_post_delivery_review_without_waiting_for_new_evidence(tmp_path):
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        await assess(loop, draft)
        await publish(loop, draft)
        loop.models.provider.result = {
            "status": "completed",
            "output": [
                call(
                    "explain_self",
                    {
                        "explanation": "I reviewed the delivered answer against the cost, repair and warranty findings. The uncertainty remains explicit; no material correction is supported by the available evidence.",
                        "tools_calling": [],
                        "wait": True,
                    },
                    "review",
                )
            ],
        }
        before = len(loop.models.provider.requests)
        await loop.run()
        requests = loop.models.provider.requests[before:]
        assert any(
            FOLLOW_THROUGH.strip()
            in json.dumps(r["input"], ensure_ascii=False).replace("\\n", "\n")
            for r in requests
        )
        assert len(loop.messages.pending("user")) == 1
        assert len(loop.store.events("answer.follow_through")) == 1
        count = len(loop.models.provider.requests)
        await loop.run()
        assert len(loop.models.provider.requests) == count
    finally:
        await close(loop)


async def test_explicit_contract_upgrade_applies_only_to_future_answers(tmp_path, monkeypatch):
    from bloom41.tool_sync import sync_tools
    from test_tool_sync import legacy

    store = Store(tmp_path)
    store.event("answer.policy", "workspace", {"policy": "required"}, key="answer-review-policy")
    store.close()
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        await assess(loop, draft)
        await publish(loop, draft)
        assert len(loop.messages.pending("user")) == 1
        loop.answer_reviews.follow_through()
        assert not loop.store.events("answer.follow_through")
        await loop.jobs.close()
        legacy(loop, monkeypatch)
        sync_tools(loop.store, "astra", update_instructions=True)
        await loop.jobs.start()
        loop.answer_reviews.follow_through()
        assert not loop.store.events("answer.follow_through")
        loop.messages.deliver(
            "user", "astra", "Summarize the supplied fixture.", message_id="new-question"
        )
        await step(
            loop,
            Actor("astra"),
            [final(message("user", "A fixture answer.", extra="kind: answer\n"))],
        )
        loop.answer_reviews.follow_through()
        reviews = loop.store.events("answer.follow_through")
        assert len(reviews) == 1 and reviews[0]["subject"] == "new-question"
    finally:
        await close(loop)


async def test_user_stopping_the_inquiry_does_not_receive_an_automatic_review_wake(tmp_path):
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        await assess(loop, draft)
        await publish(loop, draft)
        loop.messages.deliver(
            "user",
            "astra",
            "Stop investigating this question.",
            message_id="stop",
            metadata={"supersedes": {"tasks": ["question"], "reason": "User stopped the inquiry"}},
        )
        loop.answer_reviews.follow_through()
        assert not loop.store.events("answer.follow_through")
    finally:
        await close(loop)
