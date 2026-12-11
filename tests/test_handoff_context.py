import json

import pytest

from bloom41.agents import Actor
from bloom41.evidence import SearchResult
from bloom41.loop import Loop
from bloom41.references import MENTION
from test_executable_explain import batch, entry
from test_loop import final
from test_models_context import Scripted
from test_turn_provenance import dispatch


async def reading(loop, owner, number=0):
    if not loop.turn("research"):
        dispatch(loop, owner, "research", [batch(entry("read_file", path="work/source.txt"))])
    job = next(j for j in loop.jobs.states() if j["name"] == "read_file")
    source = loop.store.put(f"Original condition {number}.", "text/plain")
    loop.store.expose(source, loop.agents.path(owner))
    ref = "source:" + source["sha256"]
    value = SearchResult.create(
        f"Check condition {number}",
        {
            "source_id": ref,
            "summary": f"Finding {number}: the condition remains open.",
            "passages": [{"text": "EXACT PASSAGE " + str(number) + " x" * 1800, "source": ref}],
            "limitations": ["Primary condition has not been satisfied"],
            "reference_files": [ref],
        },
        context={"url": "https://example.com/source"},
    )
    attached = await loop.delivery.attach_value(
        owner, job, {"name": f"reading-{number}.json", "value": value.record()}
    )
    return value, loop.store.reference(attached["source"])


def setup(tmp_path):
    loop = Loop(tmp_path, Scripted())
    loop.agents.create("lead", "sol", "Check the evidence", principal=Actor("astra"))
    return loop, Actor("lead")


async def send(loop, owner, ident, body, recipient="astra"):
    dispatch(loop, owner, ident, [final(body)])
    job = next(j for j in loop.jobs.states() if j["turn"] == ident and j["name"] == "send_message")
    result = await loop.delivery.publish_message(owner, job, {"recipient": recipient})
    return loop.package(result["id"])


async def test_large_report_tree_grants_every_reading_but_only_renders_bounded_trail(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        readings = [await reading(loop, owner, n) for n in range(30)]
        body = "---\ntarget: astra\nkind: report\n---\nThe tenant condition remains open."
        package = await send(loop, owner, "report", body)
        rendered = json.dumps(loop.context.content(package))
        assert len(rendered) < 20_000
        assert "Finding" not in rendered and "Primary condition" not in rendered
        assert "Saved readings available:" in rendered
        assert "EXACT PASSAGE" not in rendered
        assert loop.store.read(package["body"]).decode() == body
        for value, short in readings:
            assert loop.delivery.path(Actor("astra"), short).read_bytes() == value.data
            assert loop.delivery.path(Actor("astra"), value.record()["source_id"]).is_file()
        trace = json.loads(
            loop.delivery.path(
                Actor("astra"), package["metadata"]["investigation_trace"]
            ).read_bytes()
        )
        assert len(trace["findings"]) == 30
        # A specifically selected reading still accompanies a subsequent report.
        selected = await send(loop, owner, "selected", body + " See " + readings[0][1] + ".")
        text = json.dumps(loop.context.content(selected))
        assert text.count("Reading summary:") == 1
        assert "EXACT PASSAGE" not in text
        # Citing an older trail must not expand its evidence tree either. An
        # explicitly selected child still gets its view after a grant-only visit.
        cited = await send(
            loop,
            owner,
            "cited-trail",
            "---\ntarget: astra\n---\nSee "
            + package["metadata"]["investigation_trace"]
            + " and "
            + readings[0][1]
            + ".",
        )
        text = json.dumps(loop.context.content(cited))
        assert text.count("Reading summary:") == 1 and len(text) < 12_000
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_reading_dedup_uses_actual_working_view_and_resets_after_compaction(tmp_path):
    loop, owner = setup(tmp_path)
    astra = Actor("astra")
    try:
        value, short = await reading(loop, owner)
        body = "---\ntarget: astra\n---\nSee " + short + "."
        first = await send(loop, owner, "first", body)
        dispatch(loop, astra, "consume", [final("")], inputs=[first["id"]])
        second = await send(loop, owner, "second", body)
        request, _ = loop.context.request(astra, [second])
        assert json.dumps(request["input"]).count("Reading summary:") == 1
        assert "Reading summary:" not in json.dumps(request["input"][-1])
        assert "already included" not in json.dumps(request["input"][-1])
        other = await send(loop, owner, "same-turn", body)
        # Compaction drops the old preview; a later explicit transfer must show it again.
        loop.models.grant(1)
        assert await loop.context.compact(astra, loop.models, force=True)
        request, _ = loop.context.request(astra, [second, other])
        assert json.dumps(request["input"]).count("Reading summary:") == 1
        assert loop.delivery.path(astra, short).read_bytes() == value.data
        assert len(loop.models.provider.requests) == 1  # Explicit scripted compaction only.
    finally:
        loop.store.close()


async def test_bare_prefixed_and_markdown_handles_forward_under_sender_grants(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        value, short = await reading(loop, owner)
        for n, reference in enumerate((short, "source:" + short, "[source](" + short + ")")):
            body = "---\ntarget: astra\n---\nInspect " + reference + "."
            package = await send(loop, owner, f"send-{n}", body)
            assert not package["metadata"].get("unavailable_sources")
            assert loop.store.read(package["body"]).decode() == body
            assert loop.delivery.path(Actor("astra"), short).read_bytes() == value.data
            assert (
                "Original condition"
                in loop.delivery.path(Actor("astra"), value.record()["source_id"]).read_text()
            )
        assert "[source](https://example.com/source)" in loop.messages.display(package)
        private = loop.store.put("Other identity's source", "text/plain")
        secret = loop.store.reference(private)
        denied = await send(loop, owner, "denied", "---\ntarget: astra\n---\nInspect " + secret)
        assert denied["metadata"]["unavailable_sources"][0]["source_id"] == secret
        with pytest.raises(FileNotFoundError):
            loop.delivery.path(Actor("astra"), secret)
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_partial_result_does_not_mark_the_whole_reading_as_visible(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        value, short = await reading(loop, owner)
        partial = loop.store.put(
            {
                "result_id": value.result_id,
                "question": "Check condition",
                "section": "coverage",
                "items": ["Captured"],
                "total_items": 1,
            }
        )
        loop.messages.deliver(
            "tool:read_result",
            "astra",
            "Requested coverage",
            message_id="partial",
            attachments=[{"name": "coverage.json", "source": partial}],
        )
        dispatch(loop, Actor("astra"), "partial-turn", [final("")], inputs=["partial"])
        package = await send(
            loop, owner, "full-after-partial", "---\ntarget: astra\n---\nInspect " + short
        )
        request, _ = loop.context.request(Actor("astra"), [package])
        assert "Reading summary:" in json.dumps(request["input"][-1])
        assert not loop.models.provider.requests
    finally:
        loop.store.close()


def test_handles_in_paths_urls_and_larger_words_are_not_transfers():
    assert MENTION.findall("See r220, `s35`, [reading](r12), and source:r220.") == [
        "r220",
        "s35",
        "r12",
        "source:r220",
    ]
    assert not MENTION.findall("work/r220.txt https://example.com/r220?ref=s35 xr220 s35_suffix")
