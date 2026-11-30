from test_models_context import scripted_response
from dataclasses import FrozenInstanceError
import hashlib
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.evidence import SearchResult
from bloom41.loop import Loop
from bloom41.context import Context
from bloom_safari.service import BrowserService
from test_delivery import done, turn
from test_models_context import Scripted, reply
from test_search import PNG
from test_search_flow import Pages, read_reply


def result_fixture():
    source = "source:" + hashlib.sha256(b"original").hexdigest()
    view = {
        "source_id": source,
        "source_sha256": source.split(":")[1],
        "summary": "Known finding with a qualification",
        "passages": [{"text": "original", "source": source, "start_char": 0, "end_char": 8}],
        "sections": [
            {"kind": "summary", "summary": "Other context", "start_line": 2, "end_line": 2}
        ],
        "coverage": [{"status": "read"}],
        "limitations": ["One document"],
        "reference_files": [source],
    }
    return source, view


def test_search_result_is_immutable_complete_and_has_a_distinct_identity():
    source, view = result_fixture()
    result = SearchResult.create("Actual question", view, context={"captured_at": "2026-11-29"})
    assert result.result_id != source
    before = result.data
    view["passages"][0]["text"] = "mutated caller value"
    result.record()["passages"][0]["text"] = "mutated returned value"
    assert result.data == before and result.record()["passages"][0]["text"] == "original"
    assert SearchResult(result.data).result_id == result.result_id
    with pytest.raises(FrozenInstanceError):
        result.data = b"changed"
    assert result.view()["reference_files"] == [result.result_id, source]
    assert "Actual question" in result.preview() and "original" in result.preview()
    assert "Other context" in result.preview() and "One document" in result.preview()


def test_compact_preview_marks_omissions_without_changing_original_reading():
    _, view = result_fixture()
    view["passages"] *= 100
    view["sections"] *= 100
    result = SearchResult.create("Question", view)
    preview = result.preview(max_chars=1400)
    assert len(preview) <= 1400
    data = json.loads(preview.split("\n", 1)[1])
    assert data["preview"]["complete"] is False
    assert data["preview"]["total_passages"] == 100
    assert data["preview"]["passages_shown"] == len(data["passages"])
    assert len(result.record()["passages"]) == 100 and len(result.record()["sections"]) == 100
    assert all(p["text"] == "original" for p in data["passages"])
    assert SearchResult.maybe(b'{"type":"search_result","version":99}') is None
    malformed = result.record()
    malformed["sections"] = ["not a summary record"]
    assert SearchResult.maybe(json.dumps(malformed).encode()) is None


async def test_completed_reading_moves_fork_lead_astra_with_no_new_model_calls(tmp_path):
    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            assert request["reasoning"]["effort"] == "medium"
            content = request["input"][0]["content"]
            assert sum(p["type"] == "input_image" for p in content) == 1
            return scripted_response(
                request,
                reply(
                    json.dumps(
                        {
                            "relevant": True,
                            "priority": 3,
                            "summary": "Agreement announced; lease not signed.",
                            "passages": [{"start_line": 2, "end_line": 2}],
                            "summaries": [
                                {"start_line": 1, "end_line": 1, "summary": "Dated source heading"},
                                {
                                    "start_line": 3,
                                    "end_line": 3,
                                    "summary": "Funding remains expected, not received",
                                },
                            ],
                            "visual_relevant": True,
                            "visual_reason": "Relevant structure",
                            "limitations": ["One source, limited screenshot"],
                        }
                    )
                ),
            ), []

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    owner = Actor("markets")
    loop.agents.create(owner.agent, "sol", "Own the investigation", principal=Actor("astra"))
    child = loop.agents.fork(owner, "child", {"input": []}, "Read one original")
    work = loop.agents.path(child) / "work"
    raw = b"November 14 source heading\nAgreement announced; lease not signed.\nFunding is expected, not yet received.\n"
    (work / "source.txt").write_bytes(raw)
    (work / "native.png").write_bytes(PNG)
    private = loop.store.put(b"Unrelated private material", "text/plain")
    loop.store.expose(private, loop.agents.path(child))
    question = "What was announced, and what remains unconfirmed?"
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            child,
            "extract",
            {
                "path": "source.txt",
                "question": question,
                "images": ["native.png"],
                "context": {
                    "url": "https://example.test/release",
                    "captured_at": "2026-11-29T12:00:00Z",
                    "capture_coverage": [{"start_y": 0, "end_y": 512}],
                    "more_below": True,
                },
            },
        )
        state = await done(loop.jobs, job["id"])
        assert state["status"] == "completed", state
        view = loop.store.json(state["result"])
        result_id = view["result_id"]
        saved = loop.delivery.path(child, result_id).read_bytes()
        manifest = SearchResult(saved).record()
        assert result_id != view["source_id"] and manifest["question"] == question
        assert manifest["context"]["captured_at"] == "2026-11-29T12:00:00Z"
        assert manifest["reader_provenance"][0]["model"] == "gpt-6-luna"
        assert manifest["reader_provenance"][0]["effort"] == "medium"
        assert manifest["reader_provenance"][0]["completed_at"]
        assert len(manifest["sections"]) == 3 and manifest["passages"][0]["text"].startswith(
            "Agreement"
        )
        for identity in (result_id, view["source_id"], *view["image_ids"]):
            with pytest.raises((FileNotFoundError, PermissionError)):
                loop.delivery.path(Actor("astra"), identity)
        (work / "source.txt").write_text("Later changed source")
        await loop.notify_jobs()
        (own_result,) = loop.messages.pending(child)
        # Full inline evidence and its linked compact preview must not be duplicated.
        assert "Completed SearchResult; existing reading" not in json.dumps(
            Context(loop.store).content(own_result)
        )
        for index, (sender, recipient) in enumerate(((child, owner), (owner, Actor("astra")))):
            text = f"---\ntarget: {recipient.scope}\n---\nUse this completed reading: {result_id}\n"
            ident = f"handoff-{index}"
            turn(loop.store, sender, ident, text)
            loop.save_turn(
                loop.turn(ident),
                input_ids=[],
                status="completed",
                agent=sender.agent,
                branch=sender.branch,
            )
            send = loop.jobs.submit(
                sender,
                "send_message",
                {
                    "recipient": recipient.scope,
                    "additional_content": {"references" if index == 0 else "results": [result_id]},
                },
                turn=ident,
            )
            assert (await done(loop.jobs, send["id"]))["status"] == "completed"
            packet = next(
                p for p in loop.messages.pending(recipient) if p["sender"] == sender.scope
            )
            assert loop.store.read(packet["body"]).decode() == text
            assert loop.delivery.path(recipient, result_id).read_bytes() == saved
            assert loop.delivery.path(recipient, view["source_id"]).read_bytes() == raw
            assert loop.delivery.path(recipient, view["image_ids"][0]).read_bytes() == PNG
            content = json.dumps(Context(loop.store).content(packet))
            assert "Completed SearchResult; existing reading" in content
            assert question in content and "lease not signed" in content
            assert "Funding remains expected" in content and "limited screenshot" in content
            read = loop.jobs.submit(recipient, "read_result", {"result_id": result_id})
            assert (await done(loop.jobs, read["id"]))["status"] == "completed"
            assert loop.store.json(loop.jobs.get(read["id"])["result"]) == view
        with pytest.raises(FileNotFoundError):
            loop.delivery.path(Actor("astra"), "source:" + private["sha256"])
        page = loop.jobs.submit(
            Actor("astra"),
            "read_result",
            {
                "result_id": result_id,
                "section": "sections",
                "start": 1,
                "limit": 1,
            },
        )
        assert (await done(loop.jobs, page["id"]))["status"] == "completed"
        part = loop.store.json(loop.jobs.get(page["id"])["result"])
        assert part["items"] == manifest["sections"][1:2] and part["next_start"] == 2
        wrong = loop.jobs.submit(
            Actor("astra"), "extract", {"path": result_id, "question": question}
        )
        assert (await done(loop.jobs, wrong["id"]))["status"] == "failed"
        assert "read_result" in loop.jobs.get(wrong["id"])["error"]
        assert len(provider.requests) == len(loop.store.events("model.started")) == 1
        assert not loop.store.events("service.started")
        loop.store.sync(rebuild=True)
        assert loop.delivery.path(Actor("astra"), result_id).read_bytes() == saved
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_result_identity_tracks_observation_but_does_not_repurchase_identical_read(tmp_path):
    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            metadata = json.loads(request["input"][0]["content"][1]["text"])
            assert "captured_at" not in metadata["context"]
            return read_reply(request)

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    loop.models.grant(2)
    loop.services["safari"] = BrowserService(loop.store, Pages)
    await loop.jobs.start()
    try:
        args = {"urls": ["https://example.test/1"], "question": "Original question"}
        job = loop.jobs.submit(Actor("astra"), "search", args)
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        first = loop.store.json(loop.jobs.get(job["id"])["result"])["selected"][0]
        assert first["result_id"] == first["evidence"]["result_id"]
        evidence = first["evidence"]
        rerun = loop.jobs.submit(
            Actor("astra"),
            "extract",
            {
                "path": evidence["source_id"],
                "question": "Original question",
                "images": evidence["image_ids"],
                "context": {**evidence["context"], "captured_at": "2026-11-30T12:00:00Z"},
            },
        )
        assert (await done(loop.jobs, rerun["id"]))["status"] == "completed"
        second = loop.store.json(loop.jobs.get(rerun["id"])["result"])
        assert second["result_id"] != first["result_id"]
        assert second["reader_provenance"] == evidence["reader_provenance"]
        assert len(loop.store.events("model.started")) == 1
        changed = loop.jobs.submit(
            Actor("astra"),
            "extract",
            {
                "path": evidence["source_id"],
                "question": "A new evidence question",
                "images": evidence["image_ids"],
                "context": evidence["context"],
            },
        )
        assert (await done(loop.jobs, changed["id"]))["status"] == "completed"
        assert len(loop.store.events("model.started")) == 2
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("kind", ["image", "partial"])
async def test_image_and_partial_readings_keep_their_actual_coverage(tmp_path, kind):
    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if kind == "image":
                assert any(p["type"] == "input_image" for p in request["input"][0]["content"])
                return scripted_response(
                    request,
                    reply(
                        json.dumps(
                            {
                                "summary": "Visible structure",
                                "limitations": ["Only this image was inspected"],
                            }
                        )
                    ),
                ), []
            metadata = json.loads(request["input"][0]["content"][1]["text"])
            first, last = metadata["first_line"], metadata["last_line"]
            if first == 1:
                return scripted_response(request, reply("Invalid reader JSON")), []
            return scripted_response(
                request,
                reply(
                    json.dumps(
                        {
                            "relevant": True,
                            "summary": "Later window read",
                            "passages": [{"start_line": first, "end_line": first}],
                            "summaries": [
                                {
                                    "start_line": first + 1,
                                    "end_line": last,
                                    "summary": "Remaining repeated text",
                                }
                            ]
                            if first < last
                            else [],
                        }
                    )
                ),
            ), []

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    path = loop.agents.path("astra") / "work" / ("image.png" if kind == "image" else "long.txt")
    path.write_bytes(PNG if kind == "image" else b"Retained original document material.\n" * 8000)
    loop.models.grant(10)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            Actor("astra"), "extract", {"path": str(path), "question": "What does this contain?"}
        )
        state = await done(loop.jobs, job["id"])
        assert state["status"] == "completed", state
        view = loop.store.json(state["result"])
        manifest = SearchResult(
            loop.delivery.path(Actor("astra"), view["result_id"]).read_bytes()
        ).record()
        if kind == "image":
            assert manifest["image_ids"] == [view["source_id"]] and manifest["passages"] == []
            assert manifest["limitations"] == ["Only this image was inspected"]
        else:
            assert len(manifest["coverage"]) > 1
            assert manifest["coverage"][0]["status"] == "unavailable"
            assert any(c["status"] == "read" for c in manifest["coverage"])
            assert manifest["limitations"] and manifest["passages"]
        count = len(provider.requests)
        retrieve = loop.jobs.submit(Actor("astra"), "read_result", {"result_id": view["result_id"]})
        assert (await done(loop.jobs, retrieve["id"]))["status"] == "completed"
        assert len(provider.requests) == count
    finally:
        await loop.jobs.close()
        loop.store.close()
