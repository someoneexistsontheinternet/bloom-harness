"""Rebuilt contexts retain directions and handles without re-expanding old evidence."""

import json

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.models import visible
from bloom41.store import encoded
from test_loop import final
from test_models_context import Scripted, reply
from test_search import PNG
from test_turn_provenance import dispatch
from test_used_evidence import reading


def attachments(loop, actor):
    result, rid, original = reading(loop, actor)
    saved = loop.store.put(result.data, "application/json")
    text = loop.store.read(original).decode()
    source_view = loop.store.put(
        {
            "source_id": "source:" + original["sha256"],
            "start_char": 0,
            "end_char": len(text),
            "text": text,
            "next_start_char": None,
        }
    )
    image = loop.store.put(PNG, "image/png")
    hidden = loop.store.put("Grant-only dependency", "text/plain")
    values = [
        {
            "name": "reading.json",
            "source": saved,
            "reading_view": "all",
            "expose": "reference",
            "preview": result.preview(),
            "links": ["source:" + original["sha256"]],
        },
        {
            "name": "source-view.json",
            "source": source_view,
            "source_view": True,
            "expose": "inline",
            "links": ["source:" + original["sha256"]],
        },
        {"name": "image.png", "source": image, "expose": "inline"},
        {"name": "original.txt", "source": original, "expose": "grant"},
        {"name": "hidden.txt", "source": hidden, "expose": "grant"},
    ]
    return result, rid, original, values


def accept(loop, actor, ident, values, *, sender="astra"):
    body = f"Exact direction {ident}: retain the date and the uncertainty."
    loop.messages.deliver(
        sender,
        actor.scope,
        body,
        message_id=ident,
        attachments=values,
        metadata={"origin": "question"},
    )
    loop.store.event(
        "turn.received",
        actor.scope,
        {"inputs": [ident], "turn": ident},
        key="turn-received:" + ident,
    )
    dispatch(loop, actor, ident, [final("")], inputs=[ident])
    return loop.package(ident), body


def texts(items):
    return [
        part.get("text", "")
        for item in items
        if isinstance(item.get("content"), list)
        for part in item["content"]
    ]


@pytest.mark.parametrize("format", ["legacy", "used-markdown"])
def test_reference_only_overrides_every_expansion_without_changing_normal_review(tmp_path, format):
    loop = Loop(tmp_path, Scripted(), evidence_view=format)
    actor = Actor("astra")
    try:
        result, rid, _, values = attachments(loop, actor)
        packet, body = accept(loop, actor, "first", values, sender="user")
        before = encoded(packet)
        normal = loop.context.content(packet)
        assert "customer constructs" in json.dumps(normal)
        assert any(p["type"] == "input_image" for p in normal["content"])
        compact = loop.context.references_only(packet)
        assert "customer constructs" not in json.dumps(compact)
        assert "preliminary facility agreement" not in json.dumps(compact)
        assert all(p["type"] == "input_text" for p in compact["content"])
        assert compact["content"][0]["text"].endswith(body)
        labels = [t for t in texts([compact]) if t.startswith("Attachment:")]
        assert len(labels) == 3 and any(rid in t for t in labels)
        assert "hidden.txt" not in json.dumps(compact)
        assert not loop.context.evidence.seen([compact]).views
        assert not loop.context.evidence.seen([compact]).ranges
        assert encoded(packet) == before
        assert loop.delivery.path(actor, rid).read_bytes() == result.data
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_sol_compaction_dedups_references_and_later_full_reviews_across_restart(tmp_path):
    provider = Scripted(reply("Keep the exact directions. Reopen the saved sources when needed."))
    loop = Loop(tmp_path, provider, evidence_view="used-markdown")
    actor = Actor("lead")
    loop.agents.create("lead", "sol", "Investigate", principal=Actor("astra"))
    try:
        result, rid, original, values = attachments(loop, Actor("astra"))
        packets = [accept(loop, actor, f"direction-{n}", values) for n in range(3)]
        old_packets = [encoded(p) for p, _ in packets]
        before = loop.context.history(actor)
        loop.models.grant(1)
        assert await loop.context.compact(actor, loop.models, force=True)
        snap = loop.context.snapshot(actor)
        prefix = loop.store.json(snap["data"]["prefix"])
        text = "\n".join(texts(prefix))
        assert "customer constructs" not in text
        assert all(body in text for _, body in packets)
        labels = [t for t in texts(prefix) if t.startswith("Attachment:")]
        assert len(labels) == len(set(labels)) == 3
        assert not loop.context.evidence.seen(prefix).views
        assert loop.store.json(snap["data"]["original"]) == before
        assert [encoded(loop.package(p["id"])) for p, _ in packets] == old_packets
        assert len(provider.requests) == 1
        assert len(encoded(visible(prefix))) < len(encoded(visible(before)))
        loop.store.close()
        loop = Loop(tmp_path, Scripted())
        assert loop.context.snapshot(actor)["key"] == snap["key"]
        assert loop.delivery.path(actor, rid).read_bytes() == result.data
        assert loop.delivery.path(
            actor, "source:" + original["sha256"]
        ).read_bytes() == loop.store.read(original)
        for n in range(2):
            loop.messages.deliver(
                "astra",
                actor.scope,
                f"Inspect the saved evidence {n}.",
                message_id=f"review-{n}",
                attachments=values,
            )
        request, _ = loop.context.request(
            actor, [loop.package("review-0"), loop.package("review-1")]
        )
        assert json.dumps(request["input"]).count("customer constructs") == 1
        assert "Who constructs the facility?" in json.dumps(request["input"])
        assert "not a completed project" in json.dumps(request["input"])
        assert len(loop.store.events("model.started")) == 1
    finally:
        loop.store.close()


async def test_answer_continuation_uses_shared_reference_only_directions(tmp_path):
    loop = Loop(tmp_path, Scripted(), evidence_view="used-markdown")
    actor = Actor("astra")
    try:
        _, _, _, values = attachments(loop, actor)
        directions = [
            accept(loop, actor, f"direction-{n}", values, sender="user") for n in range(2)
        ]
        answer = "---\ntarget: user\nkind: answer\n---\nThe qualified answer."
        loop.store.event(
            "turn.received",
            actor.scope,
            {"inputs": [], "turn": "answer"},
            key="turn-received:answer",
        )
        dispatch(loop, actor, "answer", [final(answer)])
        job = next(j for j in loop.jobs.states() if j["turn"] == "answer")
        await loop.delivery.publish_message(actor, job, {"recipient": "user"})
        loop.messages.deliver(
            "lead",
            "astra",
            "A useful follow-up.",
            message_id="late",
            metadata={"origin": "question"},
        )
        history = loop.context.history(actor)
        request, _ = loop.context.request(actor, [loop.package("late")])
        text = "\n".join(texts(request["input"]))
        assert all(body in text for _, body in directions) and answer in text
        assert "customer constructs" not in text
        labels = [t for t in texts(request["input"]) if t.startswith("Attachment:")]
        assert len(labels) == 3
        assert loop.context.history(actor) == history
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()
