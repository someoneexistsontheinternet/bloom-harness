"""Idle reports and reviewed submissions cannot silently strand a running card."""

import sys

from bloom41.agents import Actor
from bloom41.inbox import bypass
from bloom41.loop import Loop
from test_board import setup, drive, consultation
from test_loop import call, final
from test_models_context import Scripted


async def test_idle_report_gets_one_check_and_successful_reviewed_handoff(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        lead, card, _ = await setup(loop)
        worker = Actor(lead.agent, card["worker"])
        _, _, reviewer = await consultation(loop, worker, card)
        await drive(
            loop,
            reviewer,
            [final("The result is supported within scope; keep the limitation explicit.")],
        )
        await drive(loop, worker, [final("The scoped result is ready; here are its limits.")])
        loop.recover_board_handoffs()
        checks = loop.store.events("board.handoff_check")
        assert len(checks) == 1
        assert any(p["metadata"].get("board_handoff") and bypass(p) for p in loop.ready(worker))
        await drive(
            loop,
            worker,
            [
                call("submit_task", {"task_id": card["id"]}, "submit"),
                final("The scoped result, with original historical review."),
            ],
        )
        loop.recover_board_handoffs()
        assert not loop.store.events("board.handoff_escalated")
        assert loop.board.card(card["id"], lead)["status"] == "submitted"
        await drive(loop, lead, [])
        loop.recover_board_handoffs()
        assert len(loop.store.events("board.decision_check")) == 1
        await drive(
            loop,
            lead,
            [
                call(
                    "update_task",
                    {
                        "task_id": card["id"],
                        "operation": "accept",
                        "reason": "The reviewed scoped result is adequate.",
                    },
                    "accept",
                )
            ],
        )
        assert loop.board.card(card["id"], lead)["status"] == "done"
        assert not loop.status()["incomplete_handoffs"]
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_ignored_check_escalates_once_and_stays_explicit_across_reindex(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        lead, card, _ = await setup(loop)
        worker = Actor(lead.agent, card["worker"])
        await drive(loop, worker, [final("Preliminary useful findings, but no formal handoff.")])
        loop.recover_board_handoffs()
        assert len(loop.store.events("board.handoff_check")) == 1
        await drive(loop, worker, [])
        loop.recover_board_handoffs()
        assert len(loop.store.events("board.handoff_escalated")) == 1
        assert any(p["metadata"].get("board_handoff") and bypass(p) for p in loop.ready(lead))
        await drive(loop, lead, [])
        calls = len(loop.store.events("model.started"))
        loop.store.sync(rebuild=True)
        for _ in range(4):
            loop.recover_board_handoffs()
        assert len(loop.store.events("board.handoff_escalated")) == 1
        assert len(loop.store.events("model.started")) == calls
        assert not loop.ready(worker) and not loop.ready(lead)
        assert [c["id"] for c in loop.status()["incomplete_handoffs"]] == [card["id"]]
        assert loop.board.card(card["id"], lead)["status"] == "running"
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_waiting_consultation_or_real_job_does_not_trigger_completion_poll(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        lead, card, _ = await setup(loop)
        worker = Actor(lead.agent, card["worker"])
        await drive(loop, worker, [final("A useful early report.")])
        job = loop.jobs.submit(
            worker, "read_file", {"path": "work/plan.md"}, job_id="still-pending"
        )
        loop.recover_board_handoffs()
        assert not loop.store.events("board.handoff_check")
        await loop.jobs.cancel(job["id"])
        await loop.notify_jobs()
        await drive(
            loop,
            worker,
            [
                call(
                    "consult_task",
                    {"task_id": card["id"], "question": "Check the incomplete explanation."},
                    "consult",
                )
            ],
        )
        loop.recover_board_handoffs()
        assert not loop.store.events("board.handoff_check")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_historical_card_without_recovery_policy_keeps_its_lifetime(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        lead, card, _ = await setup(loop)
        loop.board.save(card, "historical-policy-fixture", recover_handoff=False)
        worker = Actor(lead.agent, card["worker"])
        await drive(loop, worker, [final("Useful ordinary findings.")])
        loop.recover_board_handoffs()
        assert not loop.store.events("board.handoff_check")
    finally:
        await loop.jobs.close()
        loop.store.close()
