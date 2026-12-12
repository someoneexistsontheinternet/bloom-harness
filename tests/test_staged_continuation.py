"""Terra can stage a result without stranding the sender's unfinished handoff."""

import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_delivery import done
from test_loop import final
from test_quiet_continuation import Sequence, continuations, quiet, setup


def ordinary(*, wait=False, failed=False):
    return quiet(
        {
            "name": "edit_file",
            "arguments": {
                "path": "work/plan.md",
                "replacements": [{"old": "missing" if failed else "pending", "new": "ready"}],
                "notify": True,
            },
        },
        wait=wait,
    )


async def settled(loop):
    for job in loop.jobs.states():
        await done(loop.jobs, job["id"])
    await loop.notify_jobs()


def stage(loop, owner):
    loop.inbox.prepare(owner)
    (packet,) = loop.ready(loop.agents.terra(owner))
    request = loop.store.by_key("inbox-request:" + packet["id"])["data"]
    loop.inbox.record(request, "stage", reason="Redundant cleanup result")
    loop.messages.file([packet], "Scripted timing decision")


@pytest.mark.parametrize(
    "disposition,failed", [("stage", False), ("deliver", False), ("stage", True)]
)
async def test_run_delivers_after_actual_timing_decision_without_replaying_action(
    tmp_path, disposition, failed
):
    body = "---\ntarget: user\nkind: answer\n---\nThe report is ready."
    loop, provider = setup(
        tmp_path,
        [ordinary(failed=failed)],
        [final(f"---\ntarget: astra\ndisposition: {disposition}\n---\nRoutine result.")],
        [final(body)],
    )
    try:
        await loop.run(seconds=5)
        assert len(provider.requests) == 3
        assert len(loop.store.events("inbox.decided")) == 1
        assert len(continuations(loop)) == (disposition == "stage")
        if disposition == "stage":
            assert continuations(loop)[0]["metadata"]["continuation_reason"] == "staged_results"
        assert loop.store.read(loop.messages.pending("user")[0]["body"]).decode() == body
        (job,) = [j for j in loop.jobs.states() if j["name"] == "edit_file"]
        assert job["status"] == ("failed" if failed else "completed")
        assert not loop.ready(Actor("astra"))
        await loop.notify_jobs()
        assert len(continuations(loop)) == (disposition == "stage")
    finally:
        loop.store.close()


@pytest.mark.parametrize("mode", ["wait", "final", "historical", "consumed"])
async def test_staging_does_not_reopen_parked_sent_historical_or_consumed_turns(tmp_path, mode):
    output = [ordinary(wait=mode == "wait")]
    if mode == "final":
        output.append(final("---\ntarget: user\n---\nAlready sent."))
    loop, _ = setup(tmp_path, output)
    owner = Actor("astra")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        if mode == "historical":
            turn = loop.turns(owner)[-1]
            loop.save_turn({k: v for k, v in turn.items() if k != "continue_staged"})
        await settled(loop)
        assert not continuations(loop)
        stage(loop, owner)
        if mode == "consumed":
            loop.messages.file(loop.messages.pending(owner), "Already handled")
        await loop.notify_jobs()
        assert not continuations(loop) and not loop.ready(owner)
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_pending_review_and_new_material_input_take_the_normal_path(tmp_path):
    loop, _ = setup(tmp_path, [ordinary()])
    owner = Actor("astra")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        await settled(loop)
        loop.inbox.prepare(owner)
        await loop.notify_jobs()
        assert not continuations(loop)  # The controller has not decided yet.
        stage(loop, owner)
        loop.messages.deliver("peer", "astra", "New evidence", message_id="new-evidence")
        await loop.notify_jobs()
        assert not continuations(loop)  # Do not bypass a new ordinary input review.
        loop.inbox.prepare(owner)
        (packet,) = loop.ready(loop.agents.terra(owner))
        request = loop.store.by_key("inbox-request:" + packet["id"])["data"]
        loop.inbox.record(request, "deliver", reason="Useful new evidence")
        loop.messages.file([packet], "Scripted timing decision")
        await loop.notify_jobs()
        assert not continuations(loop)
        assert "new-evidence" in {p["id"] for p in loop.ready(owner)}
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_restart_after_stage_completes_once_with_original_result(tmp_path):
    loop, first = setup(tmp_path, [ordinary()])
    owner = Actor("astra")
    await loop.jobs.start()
    await loop.advance(owner, loop.ready(owner))
    await settled(loop)
    stage(loop, owner)
    assert not continuations(loop)
    await loop.jobs.close()
    loop.store.close()
    provider = Sequence([final("---\ntarget: user\n---\nReport after restart.")])
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.next_tick = float("inf")
    loop.models.grant(1)
    try:
        await loop.run(seconds=5)
        assert len(first.requests) == len(provider.requests) == 1
        assert len(continuations(loop)) == 1
        assert len([j for j in loop.jobs.states() if j["name"] == "edit_file"]) == 1
        assert len(loop.messages.pending("user")) == 1
        assert "ready" in json.dumps(provider.requests[0])
    finally:
        loop.store.close()


async def test_leaf_can_send_ready_report_after_staged_uncertain_cancellation(tmp_path):
    action = quiet({"name": "cancel_job", "arguments": {"job_id": "obsolete-search"}})
    loop, provider = setup(tmp_path, [action], [final("---\ntarget: lead\n---\nPeer comparison.")])
    loop.messages.consume(loop.messages.pending("astra"), "fixture")
    owner = Actor("lead")
    loop.agents.create("lead", "sol", "Own comparison", principal=Actor("astra"))
    request, definitions = loop.context.request(owner, [])
    leaf = loop.agents.fork(
        owner,
        "price-leaf",
        {"request": loop.store.put(request), "tools": definitions},
        "Compare peers",
    )
    loop.messages.deliver("lead", leaf.scope, "Investigate and report", message_id="assignment")
    loop.jobs.submit(leaf, "read_file", {"path": "obsolete"}, job_id="obsolete-search")
    loop.jobs.state("obsolete-search", "uncertain", error="Retained cancellation uncertainty")
    await loop.jobs.start()
    try:
        await loop.advance(leaf, loop.ready(leaf))
        await settled(loop)
        stage(loop, leaf)
        await loop.notify_jobs()
        (packet,) = continuations(loop)
        assert packet["recipient"] == leaf.scope
        assert packet["metadata"]["continuation_reason"] == "staged_results"
        await loop.advance(leaf, loop.ready(leaf))
        await settled(loop)
        assert len(loop.messages.pending(owner)) == 1 and len(provider.requests) == 2
        (cancel,) = [j for j in loop.jobs.states() if j["name"] == "cancel_job"]
        assert cancel["status"] == "completed"
        assert loop.store.json(cancel["result"]) == {"status": "uncertain"}
        assert loop.jobs.get("obsolete-search")["status"] == "uncertain"
        assert "uncertain" in json.dumps(provider.requests[-1])
    finally:
        await loop.jobs.close()
        loop.store.close()
