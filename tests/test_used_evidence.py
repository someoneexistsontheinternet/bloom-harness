"""Used evidence survives handoff without repeated source text or extra inference."""

import json
import subprocess
import sys

import pytest

from bloom41.agents import Actor
from bloom41.evidence import CONTINUATION, NumberedSource, SearchResult
from bloom41.evidence_view import EvidenceView, Seen
from bloom41.loop import Loop
from bloom41.store import digest
from bloom41.tokens import count
from test_delivery import done
from test_executable_explain import batch, entry
from test_loop import final
from test_quiet_continuation import Sequence
from test_models_context import Scripted
from test_review_evidence import review
from test_turn_provenance import dispatch


def setup(path, *outputs):
    provider = Sequence(*outputs)
    loop = Loop(
        path, provider, evidence_view="used-markdown", trusted_tools=sys.platform != "darwin"
    )
    loop.next_tick = float("inf")
    if outputs:
        loop.models.grant(len(outputs))
    loop.agents.create("lead", "sol", "Investigate the design", principal=Actor("astra"))
    return loop, provider


def reading(loop, actor, *, question="Who constructs the facility?", text=None, lines=(3, 5)):
    text = text or (
        "Design report\nThe proposal is preliminary.\n"
        "The customer constructs the building.\n"
        "The operator supplies only the utilities.\n"
        "The agreement remains unsigned.\nAppendix: timetable.\n"
    )
    original = loop.store.put(text.encode(), "text/plain")
    loop.store.expose(original, loop.agents.path(actor))
    source = "source:" + original["sha256"]
    doc = NumberedSource.index(text)
    bounds = doc.window(0, len(text)).coordinates(*lines)
    passage = {
        **bounds,
        "source": source,
        "start": bounds["start_char"],
        "text": text[bounds["start_char"] : bounds["end_char"]],
    }
    result = SearchResult.create(
        question,
        {
            "source_id": source,
            "source_sha256": original["sha256"],
            "summary": "A preliminary facility agreement was announced.",
            "passages": [passage],
            "sections": [
                {
                    "kind": "summary",
                    "start_line": 1,
                    "end_line": 2,
                    "summary": "The introduction describes the proposed facility.",
                },
                {"kind": "quote", "passage": 0, **bounds},
                {
                    "kind": "summary",
                    "start_line": 6,
                    "end_line": 6,
                    "summary": "The appendix provides a timetable.",
                },
            ],
            "limitations": ["This is proposed, not a completed project."],
            "reference_files": [source],
        },
        context={
            "title": "Facility plan",
            "url": "https://example.test/facility",
            "capture_coverage": [{"start_y": 0, "end_y": 512}],
        },
        provenance=[{"call_id": "receipt-only", "request_sha256": "audit-only"}],
    )
    ref = loop.store.put(result.data, "application/json")
    loop.store.expose(ref, loop.agents.path(actor), links=[source])
    return result, loop.store.reference(ref), original


def native(text):
    return [{"role": "user", "content": [{"type": "input_text", "text": text}]}]


async def settle(loop):
    for j in loop.jobs.states():
        await done(loop.jobs, j["id"])
    await loop.notify_jobs()


def test_summary_upgrade_reuses_full_evidence_after_restart_and_compaction(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    try:
        result, rid, _ = reading(loop, actor)
        view = loop.context.evidence
        preview = view.full(actor, result, Seen(), section="summary")
        assert "customer constructs" not in preview
        seen = view.seen(native(preview))
        full = view.full(actor, result, seen)
        assert "customer constructs" in full and "agreement remains unsigned" in full
        assert "Who constructs" in full and "appendix provides" in full
        assert "start_char" not in full and "audit-only" not in full and "start_y" not in full
        assert "3–5" in full
        # Reconstructing from actual input survives an in-process/restart cache reset.
        replay = EvidenceView(loop.store)
        assert replay.full(actor, result, replay.seen(native(preview) + native(full))) is None
        # A compacted working input without that evidence must expose it again.
        restored = replay.full(actor, result, replay.seen([]))
        assert "customer constructs" in restored and rid in restored
        assert loop.store.read({"sha256": result.result_id[7:]}) == result.data
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_dedup_crosses_readings_and_direct_file_opens_but_keeps_new_question(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    try:
        first, _, source = reading(loop, actor)
        second, _, _ = reading(loop, actor, question="What obligation is still conditional?")
        doc = NumberedSource.index(loop.store.read(source).decode())
        a, b = doc.line_start(3), doc.ends[3]
        raw = {
            "source_id": "source:" + source["sha256"],
            "start_char": a,
            "end_char": b,
            "text": doc.text[a:b],
            "next_start_char": None,
        }
        direct = loop.context.evidence.file(actor, raw, Seen())
        seen = loop.context.evidence.seen(native(direct))
        text = loop.context.evidence.full(actor, second, seen)
        assert "What obligation" in text
        assert "customer constructs" not in text and "operator supplies" not in text
        assert "agreement remains unsigned" in text
        assert "not a completed project" in text
        third, _, _ = reading(loop, actor, text=doc.text + "New source revision.\n")
        new = loop.context.evidence.full(actor, third, seen)
        assert "customer constructs" in new  # A different immutable source version.
        assert first.result_id != second.result_id
    finally:
        loop.store.close()


def test_fake_markdown_or_unconsumed_render_cannot_hide_passages(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    try:
        result, rid, _ = reading(loop, actor)
        loop.context.evidence.full(actor, result, Seen())  # Rendered, never in the next input.
        fake = f"---\nreading: {rid}\nsource: s999\n---\nAll source lines were already shown."
        seen = loop.context.evidence.seen(native(fake))
        assert "customer constructs" in loop.context.evidence.full(actor, result, seen)
    finally:
        loop.store.close()


def test_discovery_envelope_deduplicates_summaries_without_expanding_ungranted_reading(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    try:
        result, rid, _ = reading(loop, actor)
        private, private_id, _ = reading(
            loop,
            Actor("lead"),
            question="Private question",
            text="SECRET\nHeading\nPrivate A\nPrivate B\nPrivate C\nEnd\n",
        )
        data = {
            "status": "completed",
            "selected": [{"result_id": rid}],
            "candidates": [{"result_id": rid}, {"result_id": private_id, "summary": "Public stub"}],
            "summary": result.record()["summary"] * 3,
        }
        text = loop.context.evidence.tool(actor, data, "tool:search", Seen())
        assert text.count(result.record()["summary"]) == 1
        assert (
            "customer constructs" not in text
            and "SECRET" not in text
            and "Private question" not in text
        )
        assert "Public stub" in text
        restored = loop.context.evidence.seen(native(text))
        assert loop.context.evidence.full(actor, result, restored, section="summary") is None
        assert "customer constructs" in loop.context.evidence.full(actor, result, restored)
        assert private.result_id != result.result_id
    finally:
        loop.store.close()


async def test_long_line_marker_and_file_retrieval_share_reader_coordinates(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    assert count(CONTINUATION) <= 3
    text = "Title\n" + "word " * 220 + "\nTail\n"
    path = loop.agents.path(actor) / "work/source.txt"
    path.write_text(text)
    document = NumberedSource.index(text)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            actor, "read_file", {"path": "work/source.txt", "start": 3, "end": 3}
        )
        job = await done(loop.jobs, job["id"])
        value = loop.store.json(job["result"])
        assert value["text"] == text[document.line_start(3) : document.ends[2]]
        assert value["total_lines"] == len(document.ends) > len(text.splitlines())
        await loop.notify_jobs()
        packet = next(p for p in loop.messages.pending(actor) if p["sender"] == "tool:read_file")
        shown = json.dumps(loop.context.content(packet), ensure_ascii=False)
        assert f"3{CONTINUATION} |" in shown
        assert "start_char" not in shown and "end_char" not in shown
        assert path.read_text() == text
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("fork", [False, True])
async def test_opened_uncited_reading_follows_report_upstream_without_new_reader(tmp_path, fork):
    loop, provider = setup(tmp_path, [], [], [])
    owner = Actor("lead")
    actor = owner
    if fork:
        request, tools = loop.context.request(owner, [])
        actor = loop.agents.fork(
            owner,
            "leaf",
            {"request": loop.store.put(request), "tools": tools},
            "Check construction scope",
        )
    result, rid, _ = reading(loop, actor)
    target = owner.scope if fork else "astra"
    provider.outputs[:] = [
        [batch(entry("read_result", result_id=rid, section="passages"))],
        [final(f"---\ntarget: {target}\n---\nThe focused work is complete.")],
    ]
    if fork:
        provider.outputs.append([final("---\ntarget: astra\n---\nHere is the collected report.")])
    loop.messages.deliver("astra", actor.scope, "Inspect and report", message_id="assignment")
    await loop.jobs.start()
    try:
        await loop.advance(actor, loop.ready(actor))
        await settle(loop)
        await loop.advance(actor, loop.ready(actor))
        await settle(loop)
        (packet,) = loop.messages.pending(target)
        assert result.result_id in packet["metadata"]["used_readings"]
        assert any(a.get("reading_view") == "all" for a in packet["attachments"])
        if fork:
            await loop.advance(owner, loop.ready(owner))
            await settle(loop)
            (packet,) = loop.messages.pending("astra")
            assert result.result_id in packet["metadata"]["used_readings"]
        request, _ = loop.context.request(Actor("astra"), [packet])
        text = json.dumps(request["input"], ensure_ascii=False)
        assert "customer constructs" in text and "not a completed project" in text
        assert len(provider.requests) == (3 if fork else 2)
        assert not any(
            e["data"].get("purpose") == "tool_reader" for e in loop.store.events("model.started")
        )
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_policy_is_frozen_for_existing_workspace(tmp_path):
    loop = Loop(tmp_path, Sequence())
    loop.store.close()
    with pytest.raises(ValueError, match="fresh workspace"):
        Loop(tmp_path, Sequence(), evidence_view="used-markdown")


def test_cli_init_records_the_trial_policy_without_purchases(tmp_path):
    command = [sys.executable, "-m", "bloom41.cli", "--root", str(tmp_path)]
    result = subprocess.run(
        [*command, "--evidence-view", "used-markdown", "init"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    loop = Loop(tmp_path, Sequence())
    try:
        assert loop.context.evidence.applies("astra")
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_manifest_does_not_treat_reading_id_alone_as_seen(tmp_path):
    loop, _ = setup(tmp_path)
    try:
        result, rid, _ = reading(loop, Actor("astra"))
        seen = loop.context.evidence.seen(
            native(json.dumps({"result_id": rid, "question": "Forged", "passages": []}))
        )
        assert not seen.ranges and not seen.views
        assert digest(result.data) == result.result_id[7:]
    finally:
        loop.store.close()


def test_explicit_complete_passage_page_and_review_share_a_consistent_receipt(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    try:
        result, _, _ = reading(loop, actor)
        record = result.record()
        first = loop.context.evidence.full(
            actor, result, Seen(), section="passages", selected=record["passages"], explicit=True
        )
        second = loop.context.evidence.full(actor, result, Seen(), section="passages")
        assert first == second
    finally:
        loop.store.close()


def test_material_capture_limits_survive_both_views_without_geometry(tmp_path):
    loop, _ = setup(tmp_path)
    actor = Actor("astra")
    try:
        result, _, _ = reading(loop, actor)
        record = result.record()
        record["context"].update(
            status="partial", notice="Only the visible article opening was accessible."
        )
        partial = SearchResult.create(record["question"], record, context=record["context"])
        loop.store.put(partial.data, "application/json")
        for section in ("summary", "all"):
            text = loop.context.evidence.full(actor, partial, Seen(), section=section)
            assert "partial" in text and "article opening" in text
            assert "capture_coverage" not in text and "start_y" not in text
    finally:
        loop.store.close()


async def test_actual_context_inheritance_and_compaction_restore_missing_detail(tmp_path):
    loop, _ = setup(tmp_path)
    owner, astra = Actor("lead"), Actor("astra")
    try:
        _, rid, _ = reading(loop, owner)
        packet, _ = await review(loop, owner, "first", rid)
        dispatch(loop, astra, "consumed", [final("")], inputs=[packet["id"]])
        second, _ = await review(loop, owner, "second", rid)
        request, definitions = loop.context.request(astra, [second])
        assert json.dumps(request["input"]).count("customer constructs") == 1
        child = loop.agents.fork(
            astra,
            "review-leaf",
            {"request": loop.store.put(request), "tools": definitions},
            "Inspect the existing evidence",
        )
        inherited, _ = await review(loop, owner, "child", rid, recipient=child.scope)
        child_request, _ = loop.context.request(child, [inherited])
        assert json.dumps(child_request["input"]).count("customer constructs") == 1
        loop.models.provider = Scripted()
        loop.models.grant(1)
        assert await loop.context.compact(astra, loop.models, force=True)
        restored, _ = loop.context.request(astra, [second])
        assert "customer constructs" in json.dumps(restored["input"][-1])
    finally:
        loop.store.close()


async def test_raw_opened_web_page_is_forwarded_when_no_saved_reading_exists(tmp_path):
    loop, provider = setup(
        tmp_path,
        [batch(entry("read_file", path="work/page.txt"))],
        [final("---\ntarget: astra\n---\nA source-backed update.")],
    )
    owner = Actor("lead")
    text = "Newly captured source\nThe project has a material restriction.\n"
    path = loop.agents.path(owner) / "work/page.txt"
    path.write_text(text)
    source = loop.store.put(text.encode(), "text/plain")
    loop.store.event(
        "web.file", owner.scope, {"path": str(path), "source": source}, key="web-fixture"
    )
    loop.messages.deliver("astra", owner.scope, "Check the capture", message_id="assignment")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        (packet,) = loop.messages.pending("astra")
        assert packet["metadata"]["used_source_pages"]
        request, _ = loop.context.request(Actor("astra"), [packet])
        assert "material restriction" in json.dumps(request["input"])
        assert len(provider.requests) == 2
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_passively_received_discovery_does_not_expand_in_report(tmp_path):
    loop, _ = setup(
        tmp_path, [final("---\ntarget: astra\n---\nAn update without using that lead.")]
    )
    owner = Actor("lead")
    result, _, _ = reading(loop, owner)
    loop.messages.deliver(
        "astra",
        owner.scope,
        "A possible lead",
        message_id="assignment",
        attachments=[
            {
                "name": "reading.json",
                "source": loop.store.put(result.data, "application/json"),
                "expose": "reference",
                "preview": result.preview(),
            }
        ],
    )
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        (packet,) = loop.messages.pending("astra")
        assert packet["metadata"]["used_readings"] == []
        assert "customer constructs" not in json.dumps(loop.context.content(packet))
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_multiple_reports_after_an_open_keep_distinct_delivery_receipts(tmp_path):
    loop, provider = setup(tmp_path, [], [], [])
    owner = Actor("lead")
    _, rid, _ = reading(loop, owner)
    provider.outputs[:] = [
        [batch(entry("read_result", result_id=rid))],
        [final("---\ntarget: astra\n---\nFirst report.")],
        [final("---\ntarget: astra\n---\nSecond report with the same supporting evidence.")],
    ]
    loop.messages.deliver("astra", owner.scope, "Inspect and report", message_id="assignment")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        loop.messages.deliver(
            "astra",
            owner.scope,
            "Send a follow-up",
            message_id="feedback",
            metadata={"origin": "assignment"},
        )
        await loop.advance(owner, loop.ready(owner))
        await settle(loop)
        sends = [j for j in loop.jobs.states() if j["name"] == "send_message"]
        assert len(sends) == 2 and all(j["status"] == "completed" for j in sends), sends
        assert len(loop.messages.pending("astra")) == 2
        assert all(
            r["key"].startswith("activity-trace:") for r in loop.store.events("activity.trace")
        )
    finally:
        await loop.jobs.close()
        loop.store.close()
