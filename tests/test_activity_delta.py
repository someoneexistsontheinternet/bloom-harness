import json

import pytest

from bloom41 import reports
from bloom41.agents import Actor
from bloom41.context import Context
from bloom41.delivery import Delivery
from bloom41.jobs import Jobs
from bloom41.messages import Messages
from bloom41.store import Store
from test_handoff_context import setup, send
from test_loop import call, final
from test_turn_provenance import dispatch, note


def trace(loop, package):
    return loop.store.json({"sha256": package["metadata"]["activity_trace"][7:]})


def work(loop, actor, number, *, origin="question"):
    turn = dispatch(
        loop,
        actor,
        f"work-{number}",
        [
            note(f"Observation {number} motivates this exact source check."),
            call("read_file", {"path": f"work/source-{number}.txt"}, f"read-{number}"),
        ],
        origin=origin,
    )
    return turn, next(
        j for j in loop.jobs.states() if j["turn"] == turn["id"] and j["name"] == "read_file"
    )


async def test_generic_messages_share_only_new_turns_and_late_tool_outcomes(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        jobs = [work(loop, owner, n)[1] for n in range(1, 5)]
        first = await send(loop, owner, "turn-5", "---\ntarget: astra\n---\nAn ordinary question?")
        a = trace(loop, first)
        assert {s["turn_number"] for s in a["steps"]} == set(range(1, 6))
        assert a["previous"] == [] and not first["metadata"].get("report")
        loop.jobs.state(
            jobs[1]["id"],
            "completed",
            result=loop.store.put({"text": "RAW RESULT MUST NOT BE INLINED"}),
        )
        for n in range(6, 10):
            work(loop, owner, n)
        second = await send(loop, owner, "turn-10", "---\ntarget: astra\n---\nA progress update.")
        b = trace(loop, second)
        assert {s["turn_number"] for s in b["steps"] if s["kind"] in ("decision", "turn")} == set(
            range(6, 11)
        )
        late = next(s for s in b["steps"] if s.get("job") == jobs[1]["id"])
        assert late["turn_number"] == 2 and late["status"] == "completed"
        assert late["id"] in {s["id"] for s in a["steps"]}
        assert b["previous"] == [first["metadata"]["activity_trace"]]
        assert first["metadata"]["activity_trace"] not in b["reference_files"]
        assert "RAW RESULT MUST NOT BE INLINED" not in json.dumps(loop.context.content(second))
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_overlapping_out_of_order_packages_dedup_in_actual_context(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        early, job = work(loop, owner, 1)
        # Freeze before publication, then allow a newer package to overtake it.
        dispatch(loop, owner, "early", [final("---\ntarget: astra\n---\nEarly update")])
        send_job = next(
            j for j in loop.jobs.states() if j["turn"] == "early" and j["name"] == "send_message"
        )
        frozen = reports.build(loop.store, owner, loop.turn("early"), "astra", send_job["id"])
        loop.jobs.state(job["id"], "failed", error="New outcome")
        newer = await send(loop, owner, "newer", "---\ntarget: astra\n---\nNew outcome")
        sent = await loop.delivery.publish_message(owner, send_job, {"recipient": "astra"})
        older = loop.package(sent["id"])
        assert trace(loop, older) == frozen
        request, _ = loop.context.request(Actor("astra"), [newer, older])
        assert "Investigation update:" not in json.dumps(request["input"][-1])
        dispatch(loop, Actor("astra"), "consume", [final("")], inputs=[newer["id"], older["id"]])
        request, _ = loop.context.request(Actor("astra"), [older])
        assert "Observation 1" not in json.dumps(request["input"][-1])
        third = await send(loop, owner, "third", "---\ntarget: astra\n---\nNext question")
        assert set(trace(loop, third)["previous"]) == {
            p["metadata"]["activity_trace"] for p in (newer, older)
        }
        assert not any(s.get("job") == job["id"] for s in trace(loop, third)["steps"])
    finally:
        loop.store.close()


async def test_recipient_task_isolation_and_full_retrieval_after_compaction(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        work(loop, owner, 1)
        first = await send(loop, owner, "first", "---\ntarget: astra\n---\nProgress")
        loop.agents.create("other", "sol", "Separate recipient", principal=Actor("astra"))
        other = await send(
            loop, owner, "other-recipient", "---\ntarget: other\n---\nProgress", "other"
        )
        assert any(
            s.get("explanation", "").startswith("Observation 1")
            for s in trace(loop, other)["steps"]
        )
        t, _ = work(loop, owner, 2, origin="separate-task")
        separate = reports.build(loop.store, owner, t, "astra", "test")
        assert {s["turn"] for s in separate["steps"]} == {t["id"]}
        dispatch(loop, Actor("astra"), "consume", [final("")], inputs=[first["id"]])
        loop.models.grant(1)
        assert await loop.context.compact(Actor("astra"), loop.models, force=True)
        request, _ = loop.context.request(Actor("astra"), [first])
        assert "Observation 1" in json.dumps(request["input"][-1])
        assert json.loads(
            loop.delivery.path(Actor("astra"), first["metadata"]["activity_trace"]).read_bytes()
        ) == trace(loop, first)
        assert loop.context.request_view(loop.store.put(request))["new_activity"]
    finally:
        loop.store.close()


async def test_prepared_failure_does_not_advance_and_restart_reuses_exact_package(
    tmp_path, monkeypatch
):
    loop, owner = setup(tmp_path)
    work(loop, owner, 1)
    real_event = loop.store.event

    def fail_delivery(kind, *args, **kwargs):
        if kind == "message.delivered":
            raise OSError("Fixture crash after materialization, before receipt")
        return real_event(kind, *args, **kwargs)

    monkeypatch.setattr(loop.store, "event", fail_delivery)
    with pytest.raises(OSError, match="Fixture crash"):
        await send(loop, owner, "first", "---\ntarget: astra\n---\nExact body\n")
    prepared = loop.store.events("message.prepared")[-1]["data"]
    known, previous = reports.delivered(
        loop.store, loop.store.events(), "astra", "question", owner.scope
    )
    assert not known and not previous
    monkeypatch.undo()
    loop.store.close()
    store = Store(tmp_path)
    try:
        store.sync(rebuild=True)
        messages = Messages(store)
        messages.recover()
        assert messages.pending("astra")[0] == prepared
        assert store.read(prepared["body"]).decode().endswith("Exact body\n")
        assert reports.delivered(store, store.events(), "astra", "question", owner.scope)[0]
        jobs = Jobs(store)
        delivery = Delivery(store, jobs)
        job = jobs.get(prepared["metadata"]["sender_job"])
        assert (await delivery.publish_message(owner, job, {"recipient": "astra"}))[
            "status"
        ] == "delivered"
        assert len(store.events("activity.trace")) == 1
        assert len(store.events("message.delivered", prepared["id"])) == 1
    finally:
        store.close()


async def test_child_forwarding_keeps_operation_identity_and_no_repeated_child_bundle(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        parent, _ = work(loop, owner, 1)
        child = loop.agents.fork(
            owner,
            "child",
            {"request": parent["request"], "tools": parent["tools"], "turn": parent["id"]},
            "Check one branch",
        )
        work(loop, child, 2)
        direct = await send(loop, child, "direct", "---\ntarget: astra\n---\nDirect finding")
        child_message = await send(
            loop, child, "to-parent", "---\ntarget: lead\n---\nFinding", "lead"
        )
        forwarded = await send(loop, owner, "forward", "---\ntarget: astra\n---\nIntegrated")
        child_ids = {s["id"] for s in trace(loop, direct)["steps"]}
        assert not child_ids.intersection(s["id"] for s in trace(loop, forwarded)["steps"])
        assert (
            child_message["metadata"]["activity_trace"] in trace(loop, forwarded)["reference_files"]
        )
        again = await send(loop, owner, "again", "---\ntarget: astra\n---\nNext update")
        assert (
            child_message["metadata"]["activity_trace"] not in trace(loop, again)["reference_files"]
        )
        assert not trace(loop, again)["forks"]
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_preview_keeps_authored_rationale_without_clipping_or_unselected_results(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        turn, _ = work(loop, owner, 1)
        value = reports.build(loop.store, owner, turn, "astra", "send")
        value["steps"][0]["explanation"] = "Long rationale " * 100
        view = reports.preview(loop.store, value)
        assert "read_file" in view and "prepared" in view
        assert "Long rationale " * 100 in view
        assert "continued in attached delta" not in view
        assert "at=" not in view and "operation=" not in view
        # Reference-only answer prefixes must not secretly expose activity.
        assert Context(loop.store).request_view(turn["request"])["activity"] == {}
    finally:
        loop.store.close()


def test_preview_keeps_complete_question_omits_capture_plumbing_and_repeated_arguments(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        turn, job = work(loop, owner, 1)
        value = reports.build(loop.store, owner, turn, "astra", "send")
        step = next(s for s in value["steps"] if s.get("job") == job["id"])
        question = "Check the original condition " + "with precise qualifications " * 100
        step.update(
            tool="extract",
            arguments={
                "question": question,
                "path": "/long/capture/page.txt",
                "context": {
                    "url": "https://example.com/filing",
                    "capture_coverage": ["NOISY COORDINATES"] * 1000,
                },
                "images": ["/long/capture/image.png"],
            },
        )
        view = reports.preview(loop.store, value)
        assert question in view and "https://example.com/filing" in view
        assert "NOISY COORDINATES" not in view and "/long/capture" not in view
        old_revision = step["revision"]
        step.update(revision=old_revision + 1, status="failed", error="Reader unavailable")
        late = reports.preview(loop.store, value, known={step["id"]: old_revision})
        assert "Reader unavailable" in late and question not in late
        step["parent"] = "parent-search"
        assert "Reader unavailable" in reports.preview(loop.store, value)
        step.update(status="completed", error=None)
        assert question not in reports.preview(loop.store, value)
        assert question == step["arguments"]["question"]  # Projection never edits the record.
    finally:
        loop.store.close()
