import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory_files import MemoryFiles
from bloom41.task_reviews import TaskReviews
from test_delivery import done
from test_loop import call, final
from test_models_context import Scripted


async def drive(loop, actor, output, packages=None):
    loop.models.provider.result = {"status": "completed", "output": output}
    loop.models.grant(1)
    await loop.advance(actor, packages if packages is not None else loop.ready(actor))
    turn = loop.turns(actor)[-1]
    jobs = [j for j in loop.jobs.states() if j.get("turn") == turn["id"]]
    for job in jobs:
        result = await done(loop.jobs, job["id"])
        assert result["status"] == "completed", result.get("error")
    await loop.notify_jobs()
    loop.retire_ready()
    return turn, {j["name"]: loop.store.json(loop.jobs.get(j["id"])["result"]) for j in jobs}


async def definition(loop):
    owner = Actor("astra")
    loop.messages.deliver(
        "user",
        owner.scope,
        "Deliver a feature with keyboard support and passing tests.",
        message_id="question",
    )
    args = {
        "path": "memory/L1/question.md",
        "text": "# Feature\n- Keyboard support\n- Passing tests",
    }
    turn, results = await drive(loop, owner, [call("edit_file", args, "define")])
    return turn, results["edit_file"]


async def proposal(loop, text, *, status="completed"):
    arguments = {
        "path": "memory/L1/question.md",
        "proposed_text": text,
        "reason": "Assess the observed result against the original expectations.",
        "task_status": status,
    }
    turn, results = await drive(loop, Actor("astra"), [call("review_task", arguments, "review")])
    return turn, results["review_task"], arguments


async def test_tool_only_finish_requests_final_assessment_before_retiring(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        await definition(loop)
        _, request, _ = await proposal(loop, "# Feature\nTests remain missing.")
        reviewer = Actor("astra", request["branch"])
        await drive(loop, reviewer, [call("finish_branch", {"reason": "Review ready"}, "finish")])
        assert not loop.agents.retired(reviewer)
        repair = loop.ready(reviewer)
        assert any(p["metadata"].get("missing_review_report") for p in repair)
        count_before = len(loop.store.events("model.started"))
        loop.retire_ready()
        assert len(loop.store.events("model.started")) == count_before
        assert len(loop.ready(reviewer)) == len(repair)
        await drive(
            loop,
            reviewer,
            [
                final(
                    "Completion is not justified: the original test requirement remains unsupported."
                )
            ],
        )
        assert loop.agents.retired(reviewer)
        plan = TaskReviews(loop.store).resolve(request["review_id"])["data"]
        assert TaskReviews(loop.store).reports(plan)
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_legacy_review_retirement_without_report_recovers_once(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        await definition(loop)
        _, request, _ = await proposal(loop, "# Feature\nTests remain missing.")
        reviewer = Actor("astra", request["branch"])
        loop.store.event(
            "branch.retirement_requested",
            reviewer.scope,
            {"turn": "old", "reason": "Old incomplete retirement"},
            key="old-finish",
        )
        loop.agents.retire_branch(reviewer, reason="Old incomplete retirement")
        reviews = TaskReviews(loop.store)
        reviews.reconcile()
        assert not loop.agents.retired(reviewer)
        repairs = [
            r
            for r in loop.store.events("message.prepared")
            if r["data"]["metadata"].get("missing_review_report")
        ]
        assert len(repairs) == 1
        reviews.reconcile()
        assert (
            len(
                [
                    r
                    for r in loop.store.events("message.prepared")
                    if r["data"]["metadata"].get("missing_review_report")
                ]
            )
            == 1
        )
        assert all(not lock.locked() for lock in loop.models.inflight.values())
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_review_returns_to_owner_and_only_exact_consumed_proposal_can_be_applied(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        original, created = await definition(loop)
        text = "# Feature\nKeyboard support implemented; the saved test report passes."
        _, requested, arguments = await proposal(loop, text)
        reviews = TaskReviews(loop.store)
        plan = reviews.resolve(requested["review_id"])["data"]
        reviewer = Actor("astra", requested["branch"])
        source = loop.store.json(original["request"])
        request, definitions = loop.context.request(reviewer, loop.ready(reviewer))
        assert (
            request["instructions"] == source["instructions"]
            and request["tools"] == source["tools"]
        )
        assert request["input"][: len(source["input"])] == source["input"]
        assert "Keyboard support" in loop.store.read(plan["assignment"]).decode()
        assert not loop.agents.has_terra(reviewer)
        assert "edit_file" not in {d["name"] for d in definitions}
        for tool, args in (
            ("bash", {"command": "true"}),
            ("send_message", {"recipient": "user", "attachments": {}}),
        ):
            with pytest.raises(PermissionError):
                loop.jobs.submit(reviewer, tool, args)
        with pytest.raises(ValueError, match="receive and consume"):
            reviews.authorize(
                Actor("astra"),
                requested["review_id"],
                arguments["path"],
                created["sha256"],
                text,
                "completed",
            )
        await drive(
            loop,
            reviewer,
            [
                call("finish_branch", {"reason": "Assessment delivered"}, "finish"),
                final(
                    "Both original requirements are supported by the supplied evidence. The current owner can decide whether to close it."
                ),
            ],
        )
        assert loop.agents.retired(reviewer)
        assert MemoryFiles(loop.store).task("astra", arguments["path"])["status"] == "active"
        with pytest.raises(ValueError, match="receive and consume"):
            reviews.authorize(
                Actor("astra"),
                requested["review_id"],
                arguments["path"],
                created["sha256"],
                text,
                "completed",
            )
        applied, results = await drive(
            loop,
            Actor("astra"),
            [
                call(
                    "edit_file",
                    {
                        "path": arguments["path"],
                        "text": text,
                        "expected_sha256": created["sha256"],
                        "review_id": requested["review_id"],
                        "task_status": "completed",
                    },
                    "apply",
                )
            ],
        )
        task = results["edit_file"]["task"]
        assert task["status"] == "completed" and task["original_checkpoint"] == original["id"]
        assert task["checkpoint_turn"] == applied["id"]
        assert (loop.agents.path("astra") / arguments["path"]).read_text() == text
        assert len(loop.store.events("task.review_requested")) == 1
        # Repeating the original proposal cannot create/revive a second reviewer.
        job = loop.jobs.get(plan["job"])
        repeated = reviews.propose(Actor("astra"), job, arguments, loop.turn(plan["turn"]))
        assert repeated == requested and loop.agents.retired(reviewer)
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_missing_requirements_do_not_auto_close_and_new_revision_rejects_stale_review(
    tmp_path,
):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        _, created = await definition(loop)
        proposed = "# Feature\nThe mouse interaction works. Complete."
        turn, request, arguments = await proposal(loop, proposed)
        reviewer = Actor("astra", request["branch"])
        await drive(
            loop,
            reviewer,
            [
                call("finish_branch", {}, "finish"),
                final(
                    "This is not complete: the original task requires keyboard support and passing tests, neither of which this evidence establishes."
                ),
            ],
        )
        assert MemoryFiles(loop.store).task("astra", arguments["path"])["status"] == "active"
        await drive(
            loop,
            Actor("astra"),
            [
                call(
                    "edit_file",
                    {
                        "path": arguments["path"],
                        "text": "# Feature\nKeyboard support, screen-reader labels, and tests.",
                        "expected_sha256": created["sha256"],
                    },
                    "refine",
                )
            ],
        )
        current = MemoryFiles(loop.store).task("astra", arguments["path"])
        with pytest.raises(ValueError, match="changed while"):
            TaskReviews(loop.store).authorize(
                Actor("astra"),
                request["review_id"],
                arguments["path"],
                current["revision"],
                proposed,
                "completed",
            )
        assert len(loop.store.events("task.review_requested")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_later_instruction_can_justify_revision_but_substitution_is_not_reviewed(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        _, created = await definition(loop)
        loop.messages.deliver(
            "user",
            "astra",
            "Keep keyboard support; defer the automated tests to the next release.",
            message_id="changed",
            metadata={"origin": "question"},
        )
        text = "# Feature\nKeyboard support now; automated tests are a separately owned follow-up."
        _, request, arguments = await proposal(loop, text, status="active")
        plan = TaskReviews(loop.store).resolve(request["review_id"])["data"]
        assignment = loop.store.read(plan["assignment"]).decode()
        assert "defer the automated tests" in assignment and "Passing tests" in assignment
        reviewer = Actor("astra", request["branch"])
        await drive(
            loop,
            reviewer,
            [
                call("finish_branch", {}, "finish"),
                final(
                    "The new user instruction justifies deferral while preserving the keyboard requirement and explicit follow-up obligation."
                ),
            ],
        )
        await drive(loop, Actor("astra"), [])  # Consume the actual returned assessment.
        reviews = TaskReviews(loop.store)
        assert reviews.authorize(
            Actor("astra"),
            request["review_id"],
            arguments["path"],
            created["sha256"],
            text,
            "active",
        )
        with pytest.raises(ValueError, match="exact reviewed"):
            reviews.authorize(
                Actor("astra"),
                request["review_id"],
                arguments["path"],
                created["sha256"],
                "Delete all requirements",
                "active",
            )
        loop.messages.deliver(
            "user",
            "astra",
            "Actually keep the tests in this release",
            message_id="newer",
            metadata={"origin": "question"},
        )
        with pytest.raises(ValueError, match="newer relevant"):
            reviews.authorize(
                Actor("astra"),
                request["review_id"],
                arguments["path"],
                created["sha256"],
                text,
                "active",
            )
    finally:
        await loop.jobs.close()
        loop.store.close()
