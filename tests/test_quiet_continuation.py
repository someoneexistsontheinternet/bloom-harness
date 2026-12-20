"""A finished quiet batch must not depend on an unrelated peer to finish its turn."""

import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.inbox import attention
from bloom41.loop import Loop
from test_delivery import done
from test_loop import call, final


def quiet(*actions, wait=False):
    return call(
        "explain_self",
        {
            "explanation": "Record completion and send the ready result.",
            "tools_calling": list(actions)
            or [
                {
                    "name": "edit_file",
                    "arguments": {
                        "path": "work/plan.md",
                        "replacements": [{"old": "pending", "new": "complete; delivering"}],
                        "notify": False,
                    },
                }
            ],
            "wait": wait,
        },
        "quiet-batch",
    )


class Sequence:
    simulated = True

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.requests = []

    async def generate(self, request):
        self.requests.append(request)
        assert self.outputs, "Unexpected extra inference"
        return {"status": "completed", "output": self.outputs.pop(0)}, []


def setup(tmp_path, *outputs):
    provider = Sequence(*outputs)
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    # These tests isolate owner turn continuation, not optional user-context gathering.
    loop.next_tick = float("inf")
    loop.models.grant(len(outputs))
    (loop.agents.path(Actor("astra")) / "work/plan.md").write_text("pending")
    loop.messages.deliver("user", "astra", "Send the ready result", message_id="question")
    return loop, provider


def continuations(loop):
    return [
        row["data"]
        for row in loop.store.events("message.prepared")
        if row["data"]["metadata"].get("turn_continuation")
    ]


async def settle(loop):
    for job in loop.jobs.states():
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
    await loop.notify_jobs()


async def test_quiet_plan_then_final_delivers_without_another_peer_or_terra_turn(tmp_path):
    body = "---\ntarget: user\nkind: answer\n---\nHere is the ready result."
    loop, provider = setup(tmp_path, [quiet()], [final(body)])
    try:
        status = await loop.run(seconds=5)
        assert not status["blocked_actors"]
        assert all(t["status"] == "completed" for t in status["turns"])
        assert len(provider.requests) == 2
        assert not loop.store.events("inbox.requested")
        assert len(continuations(loop)) == 1
        assert loop.store.read(loop.messages.pending("user")[0]["body"]).decode() == body
        assert len([j for j in loop.jobs.states() if j["name"] == "edit_file"]) == 1
        assert (loop.agents.path(Actor("astra")) / "work/plan.md").read_text() == (
            "complete; delivering"
        )
        # No repeat wake after delivery or after a further notifier pass.
        await loop.notify_jobs()
        assert len(continuations(loop)) == 1 and not loop.ready(Actor("astra"))
    finally:
        loop.store.close()


@pytest.mark.parametrize("finish", ["wait", "empty", "final"])
async def test_deliberate_parking_and_ready_final_need_no_continuation(tmp_path, finish):
    output = [] if finish == "empty" else [quiet(wait=finish == "wait")]
    if finish == "final":
        output.append(final("---\ntarget: user\n---\nAlready sent."))
    loop, provider = setup(tmp_path, output)
    try:
        await loop.run(seconds=5)
        assert len(provider.requests) == 1 and not continuations(loop)
        assert not loop.store.events("inbox.requested")
        assert bool(loop.messages.pending("user")) == (finish == "final")
    finally:
        loop.store.close()


async def test_wait_can_end_the_continuation_without_polling(tmp_path):
    loop, provider = setup(tmp_path, [quiet()], [])
    try:
        await loop.run(seconds=5)
        assert len(provider.requests) == 2 and len(continuations(loop)) == 1
        assert loop.turns(Actor("astra"))[-1]["idle"]
        assert not loop.ready(Actor("astra"))
    finally:
        loop.store.close()


async def test_queued_peer_and_quiet_result_join_the_same_continuation(tmp_path):
    loop, provider = setup(tmp_path, [quiet()], [final("---\ntarget: user\n---\nDone.")])
    owner = Actor("astra")
    loop.agents.create("lead", "sol", "Own evidence", principal=owner)
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        loop.messages.deliver(
            "lead", owner.scope, "The final check is complete.", message_id="peer"
        )
        await settle(loop)
        await loop.notify_jobs()
        loop.inbox.prepare(owner)
        assert len(continuations(loop)) == 1 and not loop.store.events("inbox.requested")
        packets = loop.ready(owner)
        assert "peer" in {p["id"] for p in packets}
        assert any(p["metadata"].get("attention") is False for p in packets)
        await loop.advance(owner, packets)
        await settle(loop)
        assert len(provider.requests) == 2 and len(loop.messages.pending("user")) == 1
        assert len(continuations(loop)) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_restart_reuses_finished_edit_and_continuation_receipt(tmp_path):
    loop, first = setup(tmp_path, [quiet()])
    owner = Actor("astra")
    await loop.jobs.start()
    await loop.advance(owner, loop.ready(owner))
    await settle(loop)
    ident = continuations(loop)[0]["id"]
    await loop.jobs.close()
    loop.store.close()
    provider = Sequence([final("---\ntarget: user\n---\nFinished after restart.")])
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.next_tick = float("inf")
    loop.models.grant(1)
    try:
        await loop.run(seconds=5)
        assert len(first.requests) == len(provider.requests) == 1
        assert [p["id"] for p in continuations(loop)] == [ident]
        assert len(loop.store.events("model.started")) == 2
        assert len([j for j in loop.jobs.states() if j["name"] == "edit_file"]) == 1
        assert len(loop.messages.pending("user")) == 1
    finally:
        loop.store.close()


@pytest.mark.parametrize("mode", ["normal", "failed", "legacy", "superseded"])
async def test_existing_result_failure_and_history_paths_are_not_replaced(tmp_path, mode):
    action = quiet()
    args = json.loads(action["arguments"])
    edit = args["tools_calling"][0]["arguments"]
    if mode == "normal":
        edit["notify"] = True
    elif mode == "failed":
        edit["replacements"][0]["old"] = "missing"
    action["arguments"] = json.dumps(args)
    loop, _ = setup(tmp_path, [action])
    owner = Actor("astra")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        turn = loop.turns(owner)[-1]
        if mode == "legacy":
            # Historical completed turns never recorded the new continuation policy.
            old = {k: v for k, v in turn.items() if k != "continue_quiet"}
            loop.save_turn(old)
        for job in loop.jobs.states():
            await done(loop.jobs, job["id"])
        if mode == "superseded":
            loop.messages.deliver(
                "user",
                owner.scope,
                "A new direction",
                message_id="new-user",
                metadata={
                    "supersedes": {"turns": [turn["id"]], "reason": "Replace the prior decision"}
                },
            )
        await loop.notify_jobs()
        assert not continuations(loop)
        packets = loop.messages.pending(owner)
        if mode in ("normal", "failed"):
            assert any(p["sender"] == "tool:edit_file" and attention(p) for p in packets)
        elif mode == "superseded":
            assert "new-user" in {p["id"] for p in loop.ready(owner)}
        else:
            assert packets and all(not attention(p) for p in packets)
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_quiet_batch_does_not_wait_for_unrelated_work_or_park_after_only_one_entry(tmp_path):
    loop, _ = setup(tmp_path, [quiet()])
    owner = Actor("astra")
    (loop.agents.path(owner) / "tools/hold.py").write_text(
        'NOTIFY_ON_SUCCESS = False\nasync def run(tool):\n    return await tool.request("hold")\n'
    )
    release = {name: asyncio.Event() for name in ("batch", "unrelated")}
    entered = {name: asyncio.Event() for name in release}

    async def hold(actor, job, args):
        name = "unrelated" if job["id"] == "unrelated" else "batch"
        entered[name].set()
        await release[name].wait()
        return {}

    loop.jobs.handlers["hold"] = hold
    loop.models.provider.outputs[0] = [
        quiet(
            json.loads(quiet()["arguments"])["tools_calling"][0],
            {"name": "hold", "arguments": {}},
        )
    ]
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        jobs = loop.jobs.states()
        loop.jobs.submit(owner, "hold", {}, job_id="unrelated", wake=False)
        edit = next(j for j in jobs if j["name"] == "edit_file")
        await done(loop.jobs, edit["id"])
        await asyncio.wait_for(asyncio.gather(*(e.wait() for e in entered.values())), 3)
        await loop.notify_jobs()
        assert not continuations(loop)
        release["batch"].set()
        for job in jobs:
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        await loop.notify_jobs()
        assert len(continuations(loop)) == 1
        assert loop.jobs.get("unrelated")["status"] == "running"
        release["unrelated"].set()
        assert (await done(loop.jobs, "unrelated"))["status"] == "completed"
    finally:
        for event in release.values():
            event.set()
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("fork", [False, True])
async def test_sol_and_leaf_receive_only_their_own_continuation(tmp_path, fork):
    loop, provider = setup(tmp_path, [quiet()], [final("---\ntarget: astra\n---\nA report.")])
    loop.messages.consume(loop.messages.pending("astra"), "fixture")
    owner = Actor("lead")
    loop.agents.create(owner.agent, "sol", "Own the investigation", principal=Actor("astra"))
    if fork:
        request, definitions = loop.context.request(owner, [])
        owner = loop.agents.fork(
            owner,
            "branch-one",
            {"request": loop.store.put(request), "tools": definitions},
            "Check one question",
        )
        # Use the ordinary parent-directed final for this leaf.
        provider.outputs[1] = [final("---\ntarget: lead\n---\nA leaf report.")]
    loop.messages.deliver("astra", owner.scope, "Check and report", message_id="assignment")
    (loop.agents.path(owner) / "work/plan.md").write_text("pending")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        (packet,) = continuations(loop)
        assert packet["recipient"] == owner.scope
        assert packet["metadata"]["origin"] == loop.turns(owner)[0]["origin"]
        loop.inbox.prepare(owner)
        assert not loop.store.events("inbox.requested")
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        target = "lead" if fork else "astra"
        assert len(loop.messages.pending(target)) == 1
        assert len(provider.requests) == 2
    finally:
        await loop.jobs.close()
        loop.store.close()
