"""Meaningful wake decisions, failure boundaries and native-loop behavior."""

import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.models import ModelFailure
from test_loop import final, call
from test_models_context import Scripted, scripted_response
from test_delivery import done


def setup(tmp_path):
    loop = Loop(tmp_path, Scripted(), heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Check sources", principal=Actor("astra"))
    return loop, Actor("lead")


def update(loop, actor, ident="update", *, sender="astra", urgent=False):
    return loop.messages.deliver(
        sender,
        actor.scope,
        "A new observation " + ident,
        message_id=ident,
        metadata={"origin": "question", "urgent": urgent},
    )


async def decide(loop, actor, disposition="deliver", *, text=None):
    loop.inbox.prepare(actor)
    terra = loop.agents.terra(actor)
    packets = loop.ready(terra)
    assert len(packets) == 1 and packets[0]["metadata"]["inbox_review"]
    body = (
        text
        if text is not None
        else f"---\ntarget: {actor.scope}\ndisposition: {disposition}\n---\nA timing reason."
    )
    loop.models.provider.result = {"status": "completed", "output": [final(body)]}
    loop.models.grant(1)
    await loop.advance(terra, packets)
    return packets[0], loop.store.by_key("inbox-decision:" + packets[0]["id"])["data"]


def legacy_hold(loop, actor, wait_for, seconds=30):
    """An accepted receipt from the old runner, not a new controller decision."""
    loop.inbox.prepare(actor)
    packet = loop.ready(loop.agents.terra(actor))[0]
    request = loop.store.by_key("inbox-request:" + packet["id"])["data"]
    decision = {
        "owner": actor.scope,
        "terra": request["terra"],
        "message_ids": request["message_ids"],
        "disposition": "hold",
        "wait_for": wait_for,
        "release_at": loop.inbox.clock() + seconds,
    }
    loop.store.event("inbox.decided", packet["id"], decision, key="inbox-decision:" + packet["id"])
    loop.messages.file([packet], "Historical review already completed")
    return packet, decision


async def test_deliver_preserves_originals_and_timing_has_no_tools_or_extra_peer_reply(tmp_path):
    loop, actor = setup(tmp_path)
    try:
        update(loop, actor)
        before = loop.messages.pending(actor)[0]
        packet, decision = await decide(loop, actor)
        assert decision["disposition"] == "deliver" and decision["fallback"] is None
        assert loop.ready(actor) == [before]
        req = loop.models.provider.requests[0]
        assert req["tools"] == [] and not req["parallel_tool_calls"]
        assert "read-only timing pass" in req["instructions"]
        assert not loop.jobs.states()
        assert len(loop.store.events("message.prepared")) == 2  # Original + internal review.
        assert loop.store.read(before["body"]).decode() == "A new observation update"
        assert (loop.agents.path(loop.agents.terra(actor)) / "outbound").is_dir()
    finally:
        loop.store.close()


async def test_stage_survives_restart_and_joins_next_user_turn_without_reinspection(tmp_path):
    loop, actor = setup(tmp_path)
    update(loop, actor)
    await decide(loop, actor, "stage")
    assert not loop.ready(actor) and not loop.inbox.waiting(actor, loop.messages.pending(actor))
    purchases = len(loop.models.provider.requests)
    for _ in range(5):
        loop.inbox.prepare(actor)
    assert len(loop.models.provider.requests) == purchases
    loop.store.sync(rebuild=True)
    loop.store.close()
    reopened = Loop(tmp_path, Scripted(), heartbeat=0.01)
    try:
        reopened.inbox.prepare(actor)
        assert not reopened.ready(actor) and len(reopened.store.events("inbox.requested")) == 1
        update(reopened, actor, "new-direction", sender="user")
        reopened.inbox.prepare(actor)
        assert {p["id"] for p in reopened.ready(actor)} == {"update", "new-direction"}
        assert not reopened.models.provider.requests
    finally:
        reopened.store.close()


@pytest.mark.parametrize("outcome", ["completed", "failed", "cancelled", "uncertain", "deadline"])
def test_legacy_hold_releases_on_named_dependency_or_deadline_without_new_model_call(
    tmp_path, outcome
):
    loop, actor = setup(tmp_path)
    clock = [1000.0]
    loop.inbox.clock = lambda: clock[0]
    try:
        job = loop.jobs.submit(
            actor, "read_file", {"path": "work/pending.txt"}, job_id="dependency"
        )
        unrelated = loop.jobs.submit(
            actor, "read_file", {"path": "work/other.txt"}, job_id="unrelated"
        )
        update(loop, actor)
        packet, d = legacy_hold(loop, actor, [job["id"]], seconds=15)
        assert not loop.ready(actor)
        for _ in range(5):
            loop.inbox.prepare(actor)
            assert not loop.ready(actor)
        assert not loop.models.provider.requests
        if outcome == "deadline":
            clock[0] = 1016
        else:
            loop.jobs.state(job["id"], outcome)
        assert [p["id"] for p in loop.ready(actor)] == ["update"]
        assert loop.jobs.get(unrelated["id"])["status"] == "prepared"
        assert loop.store.by_key("inbox-release:" + packet["id"])
        assert not loop.models.provider.requests
    finally:
        loop.store.close()


def test_legacy_hold_waits_only_selected_jobs_and_failure_releases_before_other_dependency(
    tmp_path,
):
    loop, actor = setup(tmp_path)
    try:
        for ident in ["a", "b"]:
            loop.jobs.submit(actor, "read_file", {"path": ident}, job_id=ident)
        update(loop, actor)
        legacy_hold(loop, actor, ["a", "b"])
        loop.jobs.state("a", "completed")
        assert not loop.ready(actor)
        loop.jobs.state("b", "failed", error="Unavailable")
        assert loop.ready(actor)
    finally:
        loop.store.close()


async def test_busy_owner_batches_arrivals_and_stage_never_schedules_a_wake(
    tmp_path,
):
    loop, actor = setup(tmp_path)
    clock = [1000.0]
    loop.inbox.clock = lambda: clock[0]
    try:
        loop.jobs.submit(actor, "read_file", {"path": "x"}, job_id="pending")
        update(loop, actor, "one")
        loop.inbox.prepare(actor, busy=True)
        update(loop, actor, "two")
        assert not loop.store.events("inbox.requested")
        _, d1 = await decide(loop, actor, "stage")
        assert set(d1["message_ids"]) == {"one", "two"}
        clock[0] = 10_000
        loop.inbox.prepare(actor)
        assert not loop.ready(actor)
        assert not loop.inbox.waiting(actor, loop.messages.pending(actor))
        assert len(loop.models.provider.requests) == 1
        update(loop, actor, "three")
        _, d2 = await decide(loop, actor, "deliver")
        assert "release_at" not in d1 and "release_at" not in d2
        assert len(loop.models.provider.requests) == 2
        assert {p["id"] for p in loop.ready(actor)} == {"one", "two", "three"}
        assert loop.jobs.get("pending")["status"] == "prepared"
        assert not loop.store.events("inbox.released")
    finally:
        loop.store.close()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "---\ndisposition: hold\nwait_for: [pending]\nmax_wait_seconds: 30\n---\nFormerly valid hold",
        "---\ndisposition: stage\nmax_wait_seconds: 30\n---\nTimed stage",
        "---\ndisposition: stage\nwait_for: [pending]\n---\nDependency stage",
        "---\ndisposition: hold\n---\nMissing dependencies",
        "---\ndisposition: hold\nwait_for: [foreign]\n---\nWrong job",
        "---\ndisposition: hold\nwait_for: [pending]\nmax_wait_seconds: 301\n---\nToo long",
        "---\ndisposition: hold\nwait_for: [pending]\nmax_wait_seconds: .inf\n---\nUnbounded",
        "---\ndisposition: nonsense\n---\nInvalid",
        "---\ntarget: astra\ndisposition: stage\n---\nWrong recipient",
        "---\nunclosed",
    ],
)
async def test_invalid_decision_falls_back_to_delivery_without_repair_loop(tmp_path, text):
    loop, actor = setup(tmp_path)
    try:
        loop.jobs.submit(actor, "read_file", {"path": "x"}, job_id="pending")
        loop.jobs.submit(Actor("astra"), "read_file", {"path": "x"}, job_id="foreign")
        update(loop, actor)
        _, d = await decide(loop, actor, text=text)
        assert d["disposition"] == "deliver" and d["fallback"]
        assert loop.ready(actor) and len(loop.models.provider.requests) == 1
        assert not loop.store.events("turn.explanation_rejected")
    finally:
        loop.store.close()


async def test_urgent_bypass_and_late_decision_cannot_hold_newer_work(tmp_path):
    loop, actor = setup(tmp_path)
    try:
        update(loop, actor)
        loop.inbox.prepare(actor)
        terra = loop.agents.terra(actor)
        review = loop.ready(terra)
        update(loop, actor, "urgent", urgent=True)
        assert {p["id"] for p in loop.ready(actor)} == {"update", "urgent"}
        loop.messages.consume(loop.ready(actor), "owner-turn")
        loop.inbox.prepare(actor)  # Closes the stale review.
        loop.models.provider.result = {
            "status": "completed",
            "output": [final("---\ndisposition: stage\n---\nStale reason")],
        }
        loop.models.grant(1)
        await loop.advance(terra, review)
        update(loop, actor, "later")
        loop.inbox.prepare(actor)
        assert len(loop.store.events("inbox.requested")) == 2
        assert not loop.ready(actor)
        assert (
            loop.store.events("inbox.decided")[0]["data"]["fallback"] == "inputs already consumed"
        )
    finally:
        loop.store.close()


def test_review_timeout_fails_open_and_unstarted_review_is_not_purchased(tmp_path):
    loop, actor = setup(tmp_path)
    clock = [1000.0]
    loop.inbox.clock = lambda: clock[0]
    try:
        update(loop, actor)
        loop.inbox.prepare(actor)
        assert not loop.ready(actor)
        clock[0] = 1031
        assert loop.ready(actor)
        assert not loop.ready(loop.agents.terra(actor)) and not loop.models.provider.requests
        assert loop.store.events("inbox.decided")[0]["data"]["fallback"] == "timing review deadline"
    finally:
        loop.store.close()


def test_legacy_hold_recovered_without_changing_deadline_or_buying_review_again(tmp_path):
    loop, actor = setup(tmp_path)
    loop.inbox.clock = lambda: 1000.0
    update(loop, actor)
    loop.jobs.submit(actor, "read_file", {"path": "x"}, job_id="pending")
    _, d = legacy_hold(loop, actor, ["pending"], seconds=20)
    loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    reopened.inbox.clock = lambda: 1010.0
    try:
        reopened.inbox.recover()
        reopened.inbox.prepare(actor)
        assert not reopened.ready(actor)
        assert reopened.store.events("inbox.decided")[0]["data"]["release_at"] == d["release_at"]
        reopened.jobs.state("pending", "completed")
        assert reopened.ready(actor) and not reopened.models.provider.requests
    finally:
        reopened.store.close()


def test_plan_symlink_cannot_read_outside_owner_and_snapshot_omits_bulk_results(tmp_path):
    loop, actor = setup(tmp_path / "workspace")
    try:
        secret = tmp_path / "other-task.txt"
        secret.write_text("PRIVATE OUTSIDE CONTENT")
        (loop.agents.path(actor) / "work/plan.md").symlink_to(secret)
        update(loop, actor)
        huge = loop.store.put({"text": "BULK RESULT " * 50_000})
        loop.messages.deliver(
            "tool:read_file",
            actor.scope,
            "Large result",
            message_id="bulk",
            kind="tool_result",
            attachments=[{"name": "result.json", "source": huge}],
        )
        loop.inbox.prepare(actor)
        row = loop.store.events("inbox.requested")[0]["data"]
        snapshot = loop.store.json(row["snapshot"])
        assert snapshot["plan"] is None
        assert "PRIVATE OUTSIDE CONTENT" not in json.dumps(
            snapshot
        ) and "BULK RESULT" not in json.dumps(snapshot)
        assert snapshot["updates"][1]["attachments"]
    finally:
        loop.store.close()


async def test_real_loop_stages_background_then_new_tool_input_wakes_without_timer(tmp_path):
    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            text = json.dumps(request["input"])
            if request["model"].endswith("terra"):
                content = next(
                    p["text"]
                    for i in request["input"]
                    if isinstance(i.get("content"), list)
                    for p in i["content"]
                    if "Inbox timing review for" in p.get("text", "")
                )
                snapshot = json.loads(content.split("turn.\n", 1)[1])
                target = snapshot["recipient"]
                pending = snapshot["pending_jobs"]
                if pending:
                    body = f"---\ntarget: {target}\ndisposition: stage\n---\nThe first update alone needs no response."
                else:
                    body = (
                        f"---\ntarget: {target}\ndisposition: deliver\n---\nBoth results are ready."
                    )
                output = [final(body)]
            else:
                assert "first-result" in text and "second-result" in text
                output = [final("---\ntarget: user\n---\nBoth real results arrived together.")]
            return scripted_response(request, {"status": "completed", "output": output}), []

    provider = Provider()
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Join results", principal=Actor("astra"))
    actor = Actor("lead")
    (loop.agents.path(actor) / "tools/companion.py").write_text(
        'import asyncio\nasync def run(tool):\n    await asyncio.sleep(.15)\n    return {"text":"second-result"}\n'
    )
    loop.jobs.submit(actor, "companion", {}, job_id="companion")
    loop.messages.deliver(
        "tool:first", actor.scope, "first-result", message_id="first", kind="tool_result"
    )
    loop.models.grant(5)
    try:
        result = await loop.run(seconds=3)
        assert not result["blocked_actors"]
        assert len(loop.messages.pending("user")) == 1
        assert sum(r["model"].endswith("sol") for r in provider.requests) == 1
        assert sum(r["model"].endswith("terra") for r in provider.requests) == 2
        assert [r["data"]["disposition"] for r in loop.store.events("inbox.decided")] == [
            "stage",
            "deliver",
        ]
        assert not loop.store.events("inbox.released")
        before = len(provider.requests)
        await loop.run(seconds=0.05)
        assert len(provider.requests) == before
    finally:
        loop.store.close()


async def test_failed_timing_purchase_releases_owner_without_replay(tmp_path):
    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if request["model"].endswith("terra"):
                raise ModelFailure("Timing transport failed")
            return {
                "status": "completed",
                "output": [final("---\ntarget: user\n---\nOriginal arrived.")],
            }, []

    provider = Provider()
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Handle message", principal=Actor("astra"))
    actor = Actor("lead")
    update(loop, actor)
    loop.models.grant(5)
    try:
        await loop.run(seconds=2)
        assert len(loop.messages.pending("user")) == 1
        assert sum(r["model"].endswith("terra") for r in provider.requests) == 1
        assert loop.store.events("inbox.decided")[0]["data"]["fallback"] == "Terra unavailable"
        assert len(loop.store.events("model.failed")) == 1
    finally:
        loop.store.close()


async def test_decision_persisted_before_history_replays_without_second_purchase(
    tmp_path, monkeypatch
):
    class Crash(BaseException):
        pass

    loop, actor = setup(tmp_path)
    loop.inbox.clock = lambda: 1000.0
    update(loop, actor)
    loop.jobs.submit(actor, "read_file", {"path": "pending"}, job_id="pending")
    loop.inbox.prepare(actor)
    terra = loop.agents.terra(actor)
    packets = loop.ready(terra)
    loop.models.grant(1)
    loop.models.provider.result = {
        "status": "completed",
        "output": [final("---\ndisposition: stage\n---\nNo separate response needed.")],
    }

    def crash(*args, **kwargs):
        raise Crash()

    monkeypatch.setattr(loop.context, "append", crash)
    with pytest.raises(Crash):
        await loop.advance(terra, packets)
    decision = loop.store.events("inbox.decided")[0]
    turn = loop.turns(terra)[0]
    assert turn["status"] == "responded"
    provider = loop.models.provider
    loop.store.close()
    monkeypatch.undo()
    reopened = Loop(tmp_path, provider)
    reopened.inbox.clock = lambda: 1010.0
    try:
        await reopened.advance(terra, packets, turn)
        assert len(provider.requests) == 1
        assert reopened.store.events("inbox.decided") == [decision]
        assert not reopened.ready(actor)
        assert len(reopened.store.events("history.appended", terra.scope)) == 1
    finally:
        reopened.store.close()


def test_request_recovery_uses_frozen_snapshot_after_publish_interruption(tmp_path, monkeypatch):
    loop, actor = setup(tmp_path)
    update(loop, actor)
    plan = loop.agents.path(actor) / "work/plan.md"
    plan.write_text("Original planned dependency.")

    def interrupted(*args, **kwargs):
        raise OSError("Interrupted before review delivery")

    monkeypatch.setattr(loop.inbox, "publish", interrupted)
    with pytest.raises(OSError):
        loop.inbox.prepare(actor)
    request = loop.store.events("inbox.requested")[0]["data"]
    plan.write_text("A later changed plan.")
    loop.store.close()
    monkeypatch.undo()
    reopened = Loop(tmp_path, Scripted())
    try:
        reopened.inbox.recover()
        reopened.inbox.recover()
        packets = reopened.ready(reopened.agents.terra(actor))
        assert len(packets) == 1
        text = reopened.store.read(packets[0]["body"]).decode()
        assert "Original planned dependency." in text and "A later changed plan." not in text
        assert packets[0]["id"] == request["id"] and not reopened.models.provider.requests
    finally:
        reopened.store.close()


async def test_timing_tools_are_rejected_and_foreign_terra_cannot_decide(tmp_path):
    loop, actor = setup(tmp_path)
    try:
        update(loop, actor)
        loop.inbox.prepare(actor)
        terra = loop.agents.terra(actor)
        packets = loop.ready(terra)
        forged = {"context_request": packets[0]["metadata"]}
        with pytest.raises(PermissionError):
            loop.inbox.decide(Actor("terra-astra"), forged, "---\ndisposition: stage\n---")
        loop.models.provider.result = {
            "status": "completed",
            "output": [call("search", {"query": "Do not execute this"}, "search")],
        }
        loop.models.grant(1)
        await loop.advance(terra, packets)
        assert not loop.jobs.states() and loop.ready(actor)
        assert (
            loop.store.events("inbox.decided")[0]["data"]["fallback"]
            == "Timing reviews cannot execute tools"
        )
    finally:
        loop.store.close()


async def test_stalled_review_does_not_block_owner_and_late_stage_is_ignored(tmp_path):
    began, release, owner_seen = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if request["model"].endswith("terra"):
                began.set()
                await release.wait()
                return {
                    "status": "completed",
                    "output": [final("---\ndisposition: stage\n---\nLate decision.")],
                }, []
            owner_seen.set()
            return {
                "status": "completed",
                "output": [final("---\ntarget: user\n---\nStill delivered.")],
            }, []

    provider = Provider()
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Handle updates", principal=Actor("astra"))
    clock = [1000.0]
    loop.inbox.clock = lambda: clock[0]
    update(loop, Actor("lead"))
    loop.models.grant(5)
    runner = asyncio.create_task(loop.run(seconds=3))
    try:
        await asyncio.wait_for(began.wait(), 1)
        clock[0] = 1031
        await asyncio.wait_for(owner_seen.wait(), 1)
        assert not release.is_set()
        release.set()
        await runner
        assert len(loop.messages.pending("user")) == 1
        assert loop.store.events("inbox.decided")[0]["data"]["disposition"] == "deliver"
        assert len(provider.requests) == 2
    finally:
        release.set()
        if not runner.done():
            await runner
        loop.store.close()


def test_staged_context_does_not_bypass_timing_or_wake_by_itself(tmp_path):
    loop, actor = setup(tmp_path)
    try:
        loop.messages.deliver(
            "terra-lead",
            actor.scope,
            "Background note",
            message_id="note",
            kind="context",
            metadata={
                "context_for": actor.scope,
                "disposition": "stage",
                "supplemental": True,
                "original_ids": [],
                "request_id": "old-context",
            },
        )
        loop.inbox.prepare(actor)
        assert not loop.store.events("inbox.requested")
        update(loop, actor)
        loop.inbox.prepare(actor)
        assert len(loop.store.events("inbox.requested")) == 1
        assert not loop.ready(actor)
        assert [p["id"] for p in loop.messages.pending(actor)] == ["update"]
    finally:
        loop.store.close()


def test_bad_json_attachment_keeps_reference_without_crashing_timing_snapshot(tmp_path):
    loop, actor = setup(tmp_path)
    try:
        source = loop.store.put(b"not valid JSON", "application/json")
        loop.messages.deliver(
            "astra",
            actor.scope,
            "Inspect this result",
            message_id="bad-json",
            attachments=[{"name": "bad.json", "source": source}],
        )
        loop.inbox.prepare(actor)
        snapshot = loop.store.json(loop.store.events("inbox.requested")[0]["data"]["snapshot"])
        assert snapshot["updates"][0]["attachments"][0]["name"] == "000-bad.json"
        assert loop.store.read(source) == b"not valid JSON"
    finally:
        loop.store.close()


@pytest.mark.parametrize("restart", [False, True])
async def test_missing_message_body_wakes_sender_and_delivers_frozen_draft(tmp_path, restart):
    body = "---\ntarget: user\n---\nThe late finding, with its selected evidence."

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if request["model"].endswith("terra"):
                output = [final("---\ndisposition: stage\n---\nRoutine send acknowledgement.")]
            elif len([r for r in self.requests if r["model"].endswith("sol")]) == 1:
                output = [
                    call(
                        "send_message",
                        {"recipient": "user", "attachments": {"files": ["work/evidence.txt"]}},
                        "prepare-addendum",
                    )
                ]
            else:
                assert "nothing was sent" in json.dumps(request["input"])
                output = [final(body)]
            return scripted_response(request, {"status": "completed", "output": output}), []

    provider = Provider()
    loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Report evidence", principal=Actor("astra"))
    actor = Actor("lead")
    evidence = loop.agents.path(actor) / "work/evidence.txt"
    evidence.write_text("Original selected evidence")
    update(loop, actor, urgent=True)
    loop.models.grant(4)
    try:
        await loop.advance(actor, loop.ready(actor))
        await loop.jobs.start()
        send = next(j for j in loop.jobs.states() if j["name"] == "send_message")
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        await loop.notify_jobs()
        pending = loop.messages.pending(actor)
        repair = next(p for p in pending if p["sender"] == "tool:send_message")
        assert repair["metadata"]["required_action"] == "final_message"
        snapshot = loop.inbox.snapshot(actor, [repair], [])
        attachment = snapshot["updates"][0]["attachments"][0]
        assert attachment["status"] == "needs_final_message"
        assert "final response" in attachment["instruction"]
        assert not loop.messages.pending("user")
        evidence.write_text("Later unselected revision")
        if restart:
            await loop.jobs.close()
            loop.store.close()
            loop = Loop(tmp_path, provider, heartbeat=0.01, trusted_tools=sys.platform != "darwin")
        loop.inbox.prepare(actor)
        assert loop.ready(actor) and not loop.store.events("inbox.requested")
        result = await loop.run(seconds=3)
        assert not result["blocked_actors"]
        (message,) = loop.messages.pending("user")
        assert loop.store.read(message["body"]).decode() == body
        assert loop.store.read(message["attachments"][0]["source"]) == b"Original selected evidence"
        assert loop.store.by_key("draft-used:" + send["id"])
        assert len(provider.requests) == 2  # Preparation and final; no Terra gate or polling.
        await loop.run(seconds=0.05)
        assert len(provider.requests) == 2 and len(loop.messages.pending("user")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_fork_timing_reviews_run_independently(tmp_path):
    first_started, release_first = asyncio.Event(), asyncio.Event()

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            text = json.dumps(request["input"])
            if "Inbox timing review for branch-first." in text:
                first_started.set()
                await release_first.wait()
            return {
                "status": "completed",
                "output": [final("---\ndisposition: deliver\n---\nUseful update.")],
            }, []

    loop = Loop(tmp_path, Provider())
    loop.agents.create("lead", "sol", "Parallel work", principal=Actor("astra"))
    first = loop.agents.fork(Actor("lead"), "branch-first", {}, "A")
    second = loop.agents.fork(Actor("lead"), "branch-second", {}, "B")
    for actor in (first, second):
        update(loop, actor, actor.scope)
        loop.inbox.prepare(actor)
    loop.models.grant(2)
    terra_first = loop.agents.terra(first)
    terra_second = loop.agents.terra(second)
    task = asyncio.create_task(loop.advance(terra_first, loop.ready(terra_first)))
    try:
        await asyncio.wait_for(first_started.wait(), 1)
        await asyncio.wait_for(loop.advance(terra_second, loop.ready(terra_second)), 1)
        assert loop.ready(second) and not loop.ready(first)
        release_first.set()
        await task
        assert loop.ready(first) and len(loop.models.provider.requests) == 2
    finally:
        release_first.set()
        await task
        loop.store.close()
