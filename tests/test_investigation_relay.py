"""Shared investigation steps survive drafting/peer relays without expanding raw results."""

import json

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_activity_delta import trace, work
from test_handoff_context import setup, send
from test_loop import final
from test_models_context import Scripted
from test_turn_provenance import dispatch


async def relay(loop, actor, ident, recipient, packets, *, origin="question"):
    body = f"---\ntarget: {recipient}\n---\nChanged interpretation from {ident}."
    dispatch(loop, actor, ident, [final(body)], inputs=[p["id"] for p in packets], origin=origin)
    job = next(j for j in loop.jobs.states() if j["turn"] == ident and j["name"] == "send_message")
    result = await loop.delivery.publish_message(actor, job, {"recipient": recipient})
    packet = loop.package(result["id"])
    assert loop.store.read(packet["body"]).decode() == body
    return packet


async def test_investigator_lead_drafter_astra_preserves_ids_late_outcomes_and_restart(tmp_path):
    loop, lead = setup(tmp_path)
    try:
        parent, _ = work(loop, lead, 1)
        seed = {"request": parent["request"], "tools": parent["tools"], "turn": parent["id"]}
        investigator = loop.agents.fork(
            lead, "investigator", seed, "Investigate the open assumption"
        )
        drafter = loop.agents.fork(lead, "drafter", seed, "Explain the changed interpretation")
        known = await send(loop, lead, "early", "---\ntarget: astra\n---\nInitial framing")
        work(loop, lead, 2)
        _, check = work(loop, investigator, 3)
        child = await send(
            loop, investigator, "child", "---\ntarget: lead\n---\nNew condition", "lead"
        )
        parent_report = await relay(loop, lead, "to-drafter", "drafter", [child])
        expected = {
            s["id"]: s
            for s in trace(loop, parent_report)["steps"]
            if s["kind"] == "decision" and s["turn"] in ("work-2", "work-3")
        }
        assert len(expected) == 2
        # Restart between receipt and the drafting reply; no purchases or replay.
        loop.store.close()
        loop = Loop(tmp_path, Scripted())
        forwarded = await relay(loop, drafter, "to-astra", "astra", [parent_report])
        actual = {s["id"]: s for s in trace(loop, forwarded)["steps"]}
        assert all(actual[ident] == step for ident, step in expected.items())
        assert not set(s["id"] for s in trace(loop, known)["steps"]) & set(actual)
        assert trace(loop, forwarded)["reference_files"] == []  # No recursive report bundles.
        request, _ = loop.context.request(Actor("astra"), [known, forwarded])
        text = json.dumps(request["input"])
        assert text.count("Observation 2 motivates") == text.count("Observation 3 motivates") == 1
        # A later outcome retains the original operation identity through the same route.
        loop.jobs.state(check["id"], "failed", error="The pending check failed")
        child_late = await send(
            loop, investigator, "child-late", "---\ntarget: lead\n---\nCheck failed", "lead"
        )
        parent_late = await relay(loop, lead, "lead-late", "drafter", [child_late])
        late = await relay(loop, drafter, "draft-late", "astra", [parent_late])
        changed = [s for s in trace(loop, late)["steps"] if s.get("job") == check["id"]]
        assert len(changed) == 1 and changed[0]["status"] == "failed"
        assert changed[0]["id"] == "job:" + check["id"]
        assert not any(s["id"] in expected for s in trace(loop, late)["steps"])
        # Returning a relay to an original actor does not echo its own operations.
        back = await relay(loop, drafter, "back-to-lead", "lead", [])
        assert not any(s.get("actor") == "lead" for s in trace(loop, back)["steps"])
        again = await loop.delivery.publish_message(
            drafter, loop.jobs.get(forwarded["metadata"]["sender_job"]), {"recipient": "astra"}
        )
        assert again["id"] == forwarded["id"]
        assert len(loop.store.events("message.delivered", forwarded["id"])) == 1
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


@pytest.mark.parametrize(
    "boundary", ["consumed-peer", "unconsumed-peer", "wrong-origin", "undelivered", "trace-origin"]
)
async def test_peer_relay_requires_received_same_assignment_activity(
    tmp_path, monkeypatch, boundary
):
    loop, lead = setup(tmp_path)
    try:
        loop.agents.create("peer", "sol", "Independent contribution", principal=Actor("astra"))
        peer = Actor("peer")
        _, job = work(loop, peer, 1)
        loop.jobs.state(
            job["id"], "completed", result=loop.store.put({"text": "RAW OUTPUT STAYS LOCAL"})
        )
        report = await send(
            loop, peer, "to-lead", "---\ntarget: lead\n---\nA useful finding", "lead"
        )
        packets = [] if boundary == "unconsumed-peer" else [report]
        if boundary == "undelivered":
            original = loop.store.by_key
            monkeypatch.setattr(
                loop.store,
                "by_key",
                lambda key: None if key == "message-delivered:" + report["id"] else original(key),
            )
        if boundary == "trace-origin":
            original = loop.store.json
            checksum = report["metadata"]["activity_trace"][7:]
            monkeypatch.setattr(
                loop.store,
                "json",
                lambda ref: (
                    {**original(ref), "origin": "different"}
                    if ref["sha256"] == checksum
                    else original(ref)
                ),
            )
        forwarded = await relay(
            loop,
            lead,
            "forward",
            "astra",
            packets,
            origin="different" if boundary == "wrong-origin" else "question",
        )
        source_steps = [s for s in trace(loop, forwarded)["steps"] if s.get("actor") == "peer"]
        assert bool(source_steps) == (boundary == "consumed-peer")
        assert "RAW OUTPUT STAYS LOCAL" not in json.dumps(loop.context.content(forwarded))
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_investigation_precedes_bulk_evidence_without_reordering_original_package(tmp_path):
    loop, lead = setup(tmp_path)
    try:
        work(loop, lead, 1)
        evidence = loop.agents.path(lead) / "work/evidence.txt"
        evidence.write_text("Exact supporting evidence.\n" * 400)
        body = "---\ntarget: astra\n---\nThe interpretation changed for this reason."
        dispatch(loop, lead, "report", [final(body)])
        job = next(j for j in loop.jobs.states() if j["turn"] == "report")
        attached = await loop.delivery.attach_file(lead, job, {"path": "work/evidence.txt"})
        result = await loop.delivery.publish_message(
            lead, job, {"recipient": "astra", "attachments": [attached["id"]]}
        )
        packet = loop.package(result["id"])
        order = [a["id"] for a in packet["attachments"]]
        parts = loop.context.content(packet)["content"]
        assert parts[0]["text"].endswith(body)
        assert parts[2]["text"].startswith("Investigation update:")
        evidence_index = next(
            i for i, p in enumerate(parts) if p.get("text") == evidence.read_text()
        )
        assert evidence_index > 2
        assert [a["id"] for a in packet["attachments"]] == order
        assert "Investigation update:" not in json.dumps(loop.context.references_only(packet))
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()
