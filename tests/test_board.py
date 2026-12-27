import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory_files import MemoryFiles
from test_delivery import done
from test_loop import call, final
from test_models_context import Scripted


async def drive(loop, actor, output, *, allow_failure=False):
    loop.models.provider.result = {"status": "completed", "output": output}
    loop.models.grant(1)
    await loop.advance(actor, loop.ready(actor))
    turn = loop.turns(actor)[-1]
    assert turn["status"] == "completed", turn
    jobs = [j for j in loop.jobs.states() if j.get("turn") == turn["id"]]
    results = []
    for job in jobs:
        settled = await done(loop.jobs, job["id"])
        if not allow_failure:
            assert settled["status"] == "completed", settled.get("error")
        results.append(
            (settled, loop.store.json(settled["result"]) if settled.get("result") else None)
        )
    await loop.notify_jobs()
    loop.retire_ready()
    return turn, results


async def setup(loop, *, launch=True):
    owner = Actor("astra")
    loop.messages.deliver(
        "user",
        owner.scope,
        "Explain the failures in both independent cases; test alternatives.",
        message_id="question",
    )
    turn, results = await drive(
        loop,
        owner,
        [
            call(
                "create_task",
                {
                    "title": "First failure",
                    "question": "Test causes of the first failure",
                    "expectations": "Distinguish the primary cause from contributing conditions",
                    "launch": launch,
                },
                "create",
            )
        ],
    )
    card = loop.board.cards(owner.agent)[0]
    return owner, card, turn


async def consultation(loop, worker, card, checkpoint="assignment"):
    # The worker has a completed initial decision before choosing its start view.
    await drive(loop, worker, [final("Preliminary result: A may contribute, but B is untested.")])
    loop.messages.deliver(
        "astra",
        worker.scope,
        "Compare the observations with the original expectations.",
        message_id="ask-review-" + worker.scope,
        metadata={"origin": "question"},
    )
    _, results = await drive(
        loop,
        worker,
        [
            call(
                "consult_task",
                {
                    "task_id": card["id"],
                    "question": "A passed; B remains untested. Is completion justified?",
                    "checkpoint": checkpoint,
                },
                "consult",
            )
        ],
    )
    result = next(v for j, v in results if j["name"] == "consult_task")
    plan = loop.board.consult_row(result["consultation_id"])["data"]
    reviewer = Actor(worker.agent, plan["branch"])
    return result, plan, reviewer


@pytest.mark.parametrize("checkpoint", ["assignment", "start"])
async def test_worker_consultation_preserves_prefix_and_original_disagreement(
    tmp_path, checkpoint, monkeypatch
):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, authored = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        assert card["status"] == "running"
        assert MemoryFiles(loop.store).task(owner.agent, f"memory/L1/board/{card['id']}.md")
        review, plan, reviewer = await consultation(loop, worker, card, checkpoint)
        assert not loop.agents.has_terra(reviewer)
        assessment = "A is supported, but B was not tested. The original question includes contributing conditions."
        rt, _ = await drive(
            loop,
            reviewer,
            [
                final(assessment),
                call("finish_branch", {"reason": "Assessment delivered"}, "finish"),
            ],
        )
        assert loop.agents.retired(reviewer)
        historical = loop.store.json(plan["seed"]["request"])
        current = loop.store.json(rt["request"])
        assert current["instructions"] == historical["instructions"]
        assert current["tools"] == historical["tools"]
        assert current["input"][: len(historical["input"])] == historical["input"]
        assert plan["seed"]["include_response"] == (checkpoint == "assignment")
        assert loop.board.cards(owner.agent)[0]["status"] == "running"

        report = (
            "A contributes. I agree B remains open; this scoped check supports a broader follow-up."
        )
        _, results = await drive(
            loop,
            worker,
            [
                call(
                    "submit_task",
                    {
                        "task_id": card["id"],
                        "consultation_id": review["consultation_id"],
                        "followups": [
                            {
                                "title": "Test B",
                                "question": "Does B independently explain the remaining failures?",
                                "priority": "high",
                            }
                        ],
                    },
                    "submit",
                ),
                final(report),
                call("finish_branch", {"reason": "Reviewed findings submitted"}, "done"),
            ],
        )
        updated = loop.board.cards(owner.agent)[0]
        assert updated["status"] == "submitted"
        packet = loop.store.by_key("message-prepare:" + updated["submission"]["message"])["data"]
        assert loop.store.read(packet["body"]).decode() == report
        assert any(
            loop.store.read(a["source"]).decode(errors="replace") == assessment
            for a in packet["attachments"]
        )
        assert loop.agents.retired(worker)
        # The lead can accept a qualified result and launch a new question in the same turn.
        accepted_turn, _ = await drive(
            loop,
            owner,
            [
                call(
                    "update_task",
                    {
                        "task_id": card["id"],
                        "operation": "accept",
                        "reason": "Accept the scoped result; B remains assigned follow-up work.",
                    },
                    "accept",
                ),
                call(
                    "create_task",
                    {
                        "title": "Test B",
                        "question": "Does B explain the remaining failures?",
                        "parents": [card["id"]],
                        "priority": "high",
                    },
                    "followup",
                ),
            ],
        )
        cards = loop.board.cards(owner.agent)
        assert len(cards) == 2 and cards[0]["status"] == "done" and cards[1]["status"] == "running"
        assert cards[1]["parents"] == [card["id"]]
        lead_input = loop.store.json(accepted_turn["request"])["input"]
        assert assessment in json.dumps(lead_input)
        old_input = loop.store.json(authored["request"])["input"]
        assert lead_input[: len(old_input)] == old_input
        assert loop.agents.retired(worker)  # acceptance is not an acknowledgement wake
        if checkpoint == "assignment":
            from pathlib import Path

            monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
            from build_profiler_site import build
            from profile_run import Trace

            site = tmp_path.with_name(tmp_path.name + "-site")
            data, _ = build(Trace(loop.store.root, tmp_path / "logs").build(), site, template="v42")
            assert data["v42"]["summary"]["board_cards"] == 2
            assert data["v42"]["summary"]["consultations"] == 1
            assert data["v42"]["board"][0]["status"] == "done"
            displayed = data["v42"]["reviews"][0]
            assert displayed["state"] == "Included in submission"
            assert all(displayed["prefix"].values())
            detail = json.loads((site / displayed["detail"]).read_text())
            assert detail["reports"][0]["text"] == assessment
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_parallel_card_creation_backlog_and_actor_authority(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner = Actor("astra")
        loop.messages.deliver(
            "user", owner.scope, "Investigate independent cases", message_id="question"
        )
        turn, _ = await drive(
            loop,
            owner,
            [
                call(
                    "create_task",
                    {
                        "title": name,
                        "question": "Test " + name,
                        "launch": name != "backlog",
                        "priority": priority,
                    },
                    name,
                )
                for name, priority in (("first", "normal"), ("second", "high"), ("backlog", "low"))
            ],
        )
        cards = loop.board.cards(owner.agent)
        assert len(cards) == 3 and sum(c["worker"] is not None for c in cards) == 2
        assert all(c["seed"]["turn"] == turn["id"] for c in cards)
        worker = Actor(owner.agent, cards[0]["worker"])
        with pytest.raises(PermissionError):
            loop.board.update(worker, {}, {"task_id": cards[0]["id"]}, turn)
        with pytest.raises(PermissionError):
            loop.board.card(cards[1]["id"], worker)
        with pytest.raises(PermissionError):
            loop.board.create(worker, {}, {}, turn)
        before = loop.board.render(owner.agent)
        loop.store.sync(rebuild=True)
        assert loop.board.render(owner.agent) == before
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_reportless_consultant_cannot_retire_and_original_review_is_required(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        review, plan, reviewer = await consultation(loop, worker, card)
        await drive(loop, reviewer, [call("finish_branch", {"reason": "Ready"}, "finish")])
        assert not loop.agents.retired(reviewer)
        assert any(p["metadata"].get("board_repair") for p in loop.ready(reviewer))
        with pytest.raises(PermissionError):
            loop.jobs.submit(reviewer, "create_task", {"title": "bad", "question": "bad"})
        with pytest.raises(PermissionError):
            loop.jobs.submit(reviewer, "send_message", {"recipient": "user", "attachments": {}})
        await drive(loop, reviewer, [final("The alternatives remain untested.")])
        assert loop.agents.retired(reviewer)
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_stale_consultation_cannot_close_a_revised_card(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        review, plan, reviewer = await consultation(loop, worker, card)
        await drive(loop, reviewer, [final("The first interpretation is plausible.")])
        await drive(
            loop,
            owner,
            [
                call(
                    "update_task",
                    {
                        "task_id": card["id"],
                        "operation": "revise",
                        "reason": "Later evidence changed the important alternative",
                        "question": "Test C as well as A",
                    },
                    "revise",
                )
            ],
        )
        assert loop.board.cards(owner.agent)[0]["version"] == 2
        _, results = await drive(
            loop,
            worker,
            [
                call(
                    "submit_task",
                    {"task_id": card["id"], "consultation_id": review["consultation_id"]},
                    "stale",
                ),
                final("Old proposal"),
            ],
            allow_failure=True,
        )
        bad = next(j for j, _ in results if j["name"] == "submit_task")
        assert bad["status"] == "failed" and "revision" in bad["error"]
        assert not loop.store.events("board.submitted")
        assert not any(
            loop.store.read(r["data"]["body"]).decode() == "Old proposal"
            for r in loop.store.events("message.prepared")
        )
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_missing_submission_body_is_explicit_and_can_be_repaired(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        review, plan, reviewer = await consultation(loop, worker, card)
        await drive(
            loop,
            reviewer,
            [final("This is a useful partial result; the alternative remains open.")],
        )
        # The consultation receipt is quiet. Its report must be sufficient to act.
        report_package = next(p for p in loop.ready(worker) if p["metadata"].get("consultation"))
        rendered = json.dumps(loop.context.content(report_package))
        assert review["consultation_id"] in rendered and card["id"] in rendered
        args = {"task_id": card["id"]}
        _, results = await drive(loop, worker, [call("submit_task", args, "missing")])
        prepared, value = next((j, v) for j, v in results if j["name"] == "submit_task")
        assert prepared["status"] == "completed" and value["status"] == "needs_final_message"
        from bloom41.inbox import bypass

        assert any(
            bypass(p) and p["metadata"].get("required_action") == "final_message"
            for p in loop.ready(worker)
        )
        assert not loop.store.events("board.submitted")
        await drive(
            loop,
            worker,
            [final("Partial result with an explicit remaining question.")],
        )
        assert len(loop.store.events("board.submitted")) == 1
        card = loop.board.cards(owner.agent)[0]
        assert card["status"] == "submitted"
        packet = loop.store.by_key("message-prepare:" + card["submission"]["message"])["data"]
        assert packet["metadata"]["board_submission"] == card["id"]
        assert any(
            loop.store.read(a["source"]).decode()
            == "This is a useful partial result; the alternative remains open."
            for a in packet["attachments"]
        )
        assert loop.store.by_key("draft-used:" + prepared["id"])
        loop.store.sync(rebuild=True)
        loop.board.reconcile()
        assert len(loop.store.events("board.submitted")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("mode", ["revised", "explicit_preliminary", "new_user"])
async def test_pending_submission_does_not_bypass_revision_or_routing(tmp_path, mode):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        _, _, reviewer = await consultation(loop, worker, card)
        await drive(loop, reviewer, [final("The scoped claim is supported; B remains open.")])
        _, results = await drive(
            loop, worker, [call("submit_task", {"task_id": card["id"]}, "prepare")]
        )
        prepared = next(j for j, _ in results if j["name"] == "submit_task")
        output = [final("A separate current message.")]
        if mode == "revised":
            await drive(
                loop,
                owner,
                [
                    call(
                        "update_task",
                        {
                            "task_id": card["id"],
                            "operation": "revise",
                            "question": "Also test B",
                            "reason": "New evidence changed the question",
                        },
                        "revise",
                    )
                ],
            )
        elif mode == "explicit_preliminary":
            output.insert(0, call("send_message", {"recipient": owner.scope}, "preliminary"))
        else:
            loop.messages.deliver("user", worker.scope, "A new question", message_id="new-user")
        _, results = await drive(loop, worker, output, allow_failure=mode == "revised")
        assert not loop.store.events("board.submitted")
        assert not loop.store.by_key("draft-used:" + prepared["id"])
        if mode == "revised":
            assert any("task revision" in j.get("error", "") for j, _ in results)
        else:
            packets = [
                r["data"]
                for r in loop.store.events("message.prepared")
                if loop.store.read(r["data"]["body"]).decode() == "A separate current message."
            ]
            assert len(packets) == 1 and not packets[0]["metadata"].get("board_submission")
            assert not any(
                a["name"] == "historical-assessment.md" for a in packets[0]["attachments"]
            )
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_delivery_receipt_recovers_submission_without_replaying_effects(
    tmp_path, monkeypatch
):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        review, plan, reviewer = await consultation(loop, worker, card)
        await drive(loop, reviewer, [final("A is supported; keep B open.")])
        original = loop.board.finish_submission

        def interrupted(data):
            raise RuntimeError("Interrupted after delivery, before board bookkeeping")

        monkeypatch.setattr(loop.board, "finish_submission", interrupted)
        _, result = await drive(
            loop,
            worker,
            [
                call(
                    "submit_task",
                    {
                        "task_id": card["id"],
                        "consultation_id": review["consultation_id"],
                    },
                    "submit",
                ),
                final("The scoped check is complete; B remains a separate lead."),
            ],
            allow_failure=True,
        )
        assert next(j for j, _ in result if j["name"] == "submit_task")["status"] == "failed"
        prepared = loop.store.events("board.submission_prepared")[0]["data"]
        assert loop.store.by_key("message-delivered:" + prepared["message"])
        assert not loop.store.events("board.submitted")
        calls, messages = (
            len(loop.store.events("model.started")),
            len(loop.store.events("message.delivered")),
        )
        monkeypatch.setattr(loop.board, "finish_submission", original)
        loop.store.sync(rebuild=True)
        loop.board.reconcile()
        loop.board.reconcile()
        assert len(loop.store.events("board.submitted")) == 1
        assert loop.board.cards(owner.agent)[0]["status"] == "submitted"
        assert len(loop.store.events("model.started")) == calls
        assert len(loop.store.events("message.delivered")) == messages
        with pytest.raises(ValueError, match="Read the submitted"):
            loop.board.update(
                owner,
                {"id": "unconsumed", "turn": "unused"},
                {
                    "task_id": card["id"],
                    "operation": "accept",
                    "reason": "Premature",
                },
                {},
            )
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_completed_create_replay_does_not_duplicate_worker_or_reset_decision(tmp_path):
    from bloom41.board import DEFAULTS

    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, turn = await setup(loop)
        job = next(j for j in loop.jobs.states() if j["name"] == "create_task")
        args = {**DEFAULTS["create_task"], **job["arguments"]}
        before = len(loop.store.events("branch.created"))
        loop.board.create(owner, job, args, turn)
        assert len(loop.store.events("branch.created")) == before
        loop.board.save(card, "test-cancel", status="cancelled")
        loop.board.create(owner, job, args, turn)
        assert loop.board.cards(owner.agent)[0]["status"] == "cancelled"
        assert len(loop.store.events("branch.created")) == before
    finally:
        await loop.jobs.close()
        loop.store.close()
