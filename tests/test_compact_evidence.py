import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.evidence import SearchResult, SUMMARY_INSTRUCTION
from bloom41.loop import Loop
from bloom41.references import project
from bloom41.store import encoded
from bloom41.tokens import count
from test_delivery import done
from test_models_context import Scripted
from test_search import PNG


def fixture(loop):
    actor = Actor("astra")
    source = loop.store.put(
        "Original document\n$200m expected; definitive lease unsigned.\n", "text/plain"
    )
    image = loop.store.put(PNG, "image/png")
    for ref in (source, image):
        loop.store.expose(ref, loop.agents.path(actor))
    doc, picture = "source:" + source["sha256"], "source:" + image["sha256"]
    result = SearchResult.create(
        "Actual focused question " * 40,
        {
            "source_id": doc,
            "summary": "On Nov. 12, the company expected a $200m payment for 600 MW; receipt was not established.",
            "limitations": [
                "The definitive lease remained unsigned.",
                "Figures describe a proposal, not current revenue.",
            ],
            "passages": [{"text": "EXACT SOURCE PASSAGE " * 250, "source": doc}],
            "sections": [{"kind": "summary", "summary": "OMITTED SECTION DETAIL " * 200}],
            "coverage": [{"status": "read", "summary_complete": True}],
            "visual_relevant": True,
            "visual_reason": "The table separates committed from proposed capacity.",
            "reference_files": [doc, picture],
        },
        context={
            "title": "Company filing",
            "published": "2026-11-12",
            "url": "https://example.test/filing",
            "capture_coverage": [{"huge_inventory": "layout " * 1000}],
        },
        provenance=[{"model": "fixture-luna", "diagnostic": "PROVENANCE DETAIL " * 200}],
        images=[picture],
    )
    saved = loop.store.put(result.record())
    loop.store.expose(saved, loop.agents.path(actor), links=[doc, picture])
    return result, saved


def test_compact_finding_preserves_numbers_conditions_and_originals(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        result, saved = fixture(loop)
        raw = result.data
        view = result.compact_view(render=lambda v: v)
        assert view["summary"] == result.record()["summary"]
        assert view["limitations"] == result.record()["limitations"]
        assert view["published"] == "2026-11-12" and view["preview"]["images"] == 1
        assert view["preview"]["visual_relevant"] is True
        assert (
            result.view()["visual_reason"]
            == "The table separates committed from proposed capacity."
        )
        text = result.preview(render=lambda value: project(value, loop.store.present_reference))
        assert count(text) < 250
        assert all(
            s not in text
            for s in (
                "EXACT SOURCE PASSAGE",
                "OMITTED SECTION DETAIL",
                "PROVENANCE DETAIL",
                "huge_inventory",
                "Actual focused question",
            )
        )
        assert result.data == raw == loop.store.read(saved)
        assert SearchResult.from_view(result.view()) == result
        forged = {**result.view(), "summary": "Invented statement"}
        assert SearchResult.from_view(forged) is None
        assert SearchResult.compact_views(forged) == forged
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


@pytest.mark.parametrize("expose", ["inline", "reference"])
def test_oversized_finding_is_not_separated_from_its_qualification(tmp_path, expose):
    loop = Loop(tmp_path, Scripted())
    try:
        result, _ = fixture(loop)
        data = result.record()
        data["limitations"] = ["Long condition " * 1000 + "Payment has NOT been received."]
        huge = SearchResult(encoded(data))
        preview = huge.compact_view()
        assert preview["preview"]["summary_omitted"] is True
        assert "summary" not in preview and "retrieve" in preview["notice"]
        assert huge.view()["limitations"] == data["limitations"]
        assert not SearchResult.embedded_ids(preview, complete=True)
        loop.messages.deliver(
            "lead",
            "astra",
            "Large reading",
            message_id="large",
            attachments=[
                {
                    "name": "reading.json",
                    "source": loop.store.put(huge.record()),
                    "expose": expose,
                    "preview": huge.preview(),
                }
            ],
        )
        shown = set()
        content = loop.context.content(loop.package("large"), shown_readings=shown)
        assert "summary_omitted" in json.dumps(content)
        assert huge.result_id not in shown
    finally:
        loop.store.close()


async def test_automatic_result_is_compact_but_explicit_retrieval_and_images_remain_exact(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    result, saved = fixture(loop)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(actor, "extract", {"path": "unused", "question": "fixture"})
        attached = await loop.delivery.attach_value(
            actor, job, {"name": "result.json", "value": result.view()}
        )
        items = [
            loop.store.by_key(i)["data"] for i in [attached["id"], *attached.get("related", [])]
        ]
        loop.messages.deliver(
            "tool:extract", "astra", "Completed", message_id="automatic", attachments=items
        )
        automatic = json.dumps(loop.context.content(loop.package("automatic")))
        assert "$200m" in automatic and "unsigned" in automatic
        assert "EXACT SOURCE PASSAGE" not in automatic and "PROVENANCE DETAIL" not in automatic
        loop.jobs.state(job["id"], "completed", result=loop.store.put(result.view()))
        read = loop.jobs.submit(actor, "read_result", {"result_id": result.result_id})
        assert (await done(loop.jobs, read["id"]))["status"] == "completed"
        assert loop.store.json(loop.jobs.get(read["id"])["result"]) == result.view()
        await loop.notify_jobs()
        packet = next(p for p in loop.messages.pending(actor) if p["sender"] == "tool:read_result")
        explicit = json.dumps(loop.context.content(packet))
        assert "EXACT SOURCE PASSAGE" in explicit and "OMITTED SECTION DETAIL" in explicit
        image = loop.jobs.submit(actor, "read_file", {"path": result.record()["image_ids"][0]})
        assert (await done(loop.jobs, image["id"]))["status"] == "completed"
        assert loop.delivery.path(actor, result.record()["image_ids"][0]).read_bytes() == PNG
        assert loop.delivery.path(actor, result.result_id).read_bytes() == loop.store.read(saved)
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_nested_projection_deduplicates_without_rewriting_user_json(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        result, _ = fixture(loop)
        value = {
            "selected": [{"evidence": result.view()}, {"evidence": result.view()}],
            "status": "completed",
        }
        projected = SearchResult.compact_views(value)
        assert projected["selected"][0]["evidence"]["preview"]["kind"] == "summary"
        assert "already shown" in projected["selected"][1]["evidence"]["detail"]
        assert value["selected"][0]["evidence"] == result.view()
        raw = json.dumps(value, indent=2)
        source = loop.store.put(raw.encode(), "application/json")
        loop.messages.deliver(
            "user",
            "astra",
            "Exact JSON",
            message_id="json",
            attachments=[{"name": "data.json", "source": source}],
        )
        content = loop.context.content(loop.package("json"))
        assert raw in [p.get("text") for p in content["content"]]
        assert "dates, amounts, units" in SUMMARY_INSTRUCTION
    finally:
        loop.store.close()


def test_unknown_visual_relevance_is_not_reported_as_irrelevant(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        result, _ = fixture(loop)
        data = result.record()
        data.pop("visual_relevant")
        data.pop("visual_reason")
        preview = SearchResult(encoded(data)).compact_view()["preview"]
        assert preview["images"] == 1 and "visual_relevant" not in preview
    finally:
        loop.store.close()
