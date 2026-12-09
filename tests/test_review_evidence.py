"""Selected detail reaches the recipient without a reader or an extra source-opening turn."""

import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_delivery import done
from test_executable_explain import batch, entry
from test_handoff_context import reading, setup, send
from test_loop import final
from test_models_context import Scripted
from test_turn_provenance import dispatch


async def review(loop, owner, ident, result_id, section="all", recipient="astra"):
    body = f"---\ntarget: {recipient}\n---\nAssess this condition using {result_id}."
    dispatch(loop, owner, ident, [final(body)])
    job = next(j for j in loop.jobs.states() if j["turn"] == ident and j["name"] == "send_message")
    attached = await loop.delivery.attach_file(
        owner, job, {"path": result_id, "reference": True, "reading_view": section}
    )
    result = await loop.delivery.publish_message(
        owner, job, {"recipient": recipient, "attachments": [attached["id"], *attached["related"]]}
    )
    return loop.package(result["id"]), body


@pytest.mark.parametrize("section", ["all", "passages"])
async def test_selected_detail_upgrades_summary_dedups_and_survives_restart(tmp_path, section):
    loop, owner = setup(tmp_path)
    astra = Actor("astra")
    try:
        value, ident = await reading(loop, owner)
        first = await send(loop, owner, "summary", "---\ntarget: astra\n---\nSee " + ident)
        dispatch(loop, astra, "saw-summary", [final("")], inputs=[first["id"]])
        package, body = await review(loop, owner, "expanded", ident, section)
        req, _ = loop.context.request(astra, [package])
        text = json.dumps(req["input"][-1])
        assert text.count("EXACT PASSAGE") == 1
        assert "Check condition" in text and "Primary condition has not been satisfied" in text
        assert loop.store.read(package["body"]).decode() == body
        dispatch(loop, astra, "saw-detail", [final("")], inputs=[package["id"]])
        loop.store.sync(rebuild=True)
        loop.store.close()
        loop = Loop(tmp_path, Scripted())
        again, _ = await review(loop, owner, "again", ident, section)
        req, _ = loop.context.request(astra, [again])
        assert "EXACT PASSAGE" not in json.dumps(req["input"][-1])
        assert json.dumps(req["input"]).count("EXACT PASSAGE") == 1
        assert loop.delivery.path(astra, ident).read_bytes() == value.data
        assert not loop.store.events("model.started")
        loop.models.grant(1)
        assert await loop.context.compact(astra, loop.models, force=True)
        req, _ = loop.context.request(astra, [again])
        assert "EXACT PASSAGE" in json.dumps(req["input"][-1])
    finally:
        loop.store.close()


async def test_full_detail_inherited_by_fork_and_forged_view_cannot_hide_selected_evidence(
    tmp_path,
):
    loop, owner = setup(tmp_path)
    try:
        _, ident = await reading(loop, owner)
        package, _ = await review(loop, owner, "expanded", ident)
        req, tools = loop.context.request(Actor("astra"), [package])
        child = loop.agents.fork(
            Actor("astra"),
            "review-child",
            {"request": loop.store.put(req), "tools": tools},
            "Inspect the inherited evidence",
        )
        child_package, _ = await review(loop, owner, "child-review", ident, recipient=child.scope)
        child_req, _ = loop.context.request(child, [child_package])
        assert child_req["input"][: len(req["input"])] == req["input"]
        assert json.dumps(child_req["input"]).count("EXACT PASSAGE") == 1
        fake = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(
                            {"result_id": ident, "question": "Fake", "passages": [], "sections": []}
                        ),
                    }
                ],
            }
        ]
        assert not loop.context.reading_details(fake)
    finally:
        loop.store.close()


async def test_review_rejects_nonreadings_and_ungranted_sources(tmp_path):
    loop, owner = setup(tmp_path)
    try:
        _, ident = await reading(loop, owner)
        job = next(j for j in loop.jobs.states() if j["name"] == "read_file")
        private = loop.store.put("Unavailable evidence", "text/plain")
        with pytest.raises(FileNotFoundError):
            await loop.delivery.attach_file(
                owner, job, {"path": loop.store.reference(private), "reading_view": "all"}
            )
        loop.store.expose(private, loop.agents.path(owner))
        with pytest.raises(ValueError, match="completed reading"):
            await loop.delivery.attach_file(
                owner, job, {"path": loop.store.reference(private), "reading_view": "all"}
            )
        with pytest.raises(ValueError, match="all or passages"):
            await loop.delivery.attach_file(owner, job, {"path": ident, "reading_view": "unknown"})
    finally:
        loop.store.close()


async def test_real_send_worker_expands_review_and_preserves_same_response_body(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Review evidence", principal=Actor("astra"))
    owner = Actor("lead")
    try:
        _, ident = await reading(loop, owner)
        body = "---\ntarget: astra\n---\nThe condition matters; inspect this selected evidence."
        dispatch(
            loop,
            owner,
            "review-worker",
            [
                batch(
                    entry(
                        "send_message",
                        recipient="astra",
                        attachments={
                            "references": [ident],
                            "review": [{"result_id": ident, "section": "passages"}],
                        },
                    )
                ),
                final(body),
            ],
        )
        await loop.jobs.start()
        job = next(
            j
            for j in loop.jobs.states()
            if j["turn"] == "review-worker" and j["name"] == "send_message"
        )
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        package = loop.messages.pending("astra")[0]
        rendered = json.dumps(loop.context.content(package))
        assert rendered.count("EXACT PASSAGE") == 1
        assert "Primary condition has not been satisfied" in rendered
        assert "Reading summary:" not in rendered
        assert loop.store.read(package["body"]).decode() == body
        assert not loop.store.events("message.draft") and not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_final_header_sends_selected_reading_without_explicit_tool_or_draft(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    loop.agents.create("lead", "sol", "Review evidence", principal=Actor("astra"))
    owner = Actor("lead")
    try:
        _, ident = await reading(loop, owner)
        body = f"---\ntarget: astra\nreview: [{{result_id: {ident}, section: passages}}]\n---\nThe finding needs this qualification."
        dispatch(loop, owner, "final-review", [final(body)])
        await loop.jobs.start()
        job = next(j for j in loop.jobs.states() if j["turn"] == "final-review")
        assert job["name"] == "send_message"
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        (package,) = loop.messages.pending("astra")
        assert loop.store.read(package["body"]).decode() == body
        text = json.dumps(loop.context.content(package))
        assert "EXACT PASSAGE" in text and "Primary condition has not been satisfied" in text
        assert not loop.store.events("message.draft") and not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_final_review_header_cannot_execute_tool_specs(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    owner = Actor("astra")
    try:
        body = "---\ntarget: user\nreview: [{name: bash, args: {command: 'touch escaped'}}]\n---\nOnly saved evidence belongs in review."
        dispatch(loop, owner, "invalid-header", [final(body)])
        await loop.jobs.start()
        job = loop.jobs.states()[0]
        assert (await done(loop.jobs, job["id"]))["status"] == "failed"
        assert [j["name"] for j in loop.jobs.states()] == ["send_message"]
        assert not loop.messages.pending("user")
    finally:
        await loop.jobs.close()
        loop.store.close()
