import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom_safari.service import BrowserService
from test_delivery import done, turn
from test_loop import call, final
from test_models_context import Scripted
from test_search_flow import Pages, read_reply


async def test_direct_urls_need_a_reading_question_but_no_discovery_query(tmp_path):
    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            return read_reply(request)

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.services["safari"] = BrowserService(loop.store, Pages)
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        args = {"question": "Actual reading question", "urls": ["https://example.test/1"]}
        job = loop.jobs.submit(Actor("astra"), "search", args)
        terminal = await done(loop.jobs, job["id"])
        assert terminal["status"] == "completed", terminal
        assert len(provider.requests) == 1
        assert loop.store.json(terminal["result"])["selected"]
        job = loop.jobs.submit(Actor("astra"), "search", {"urls": args["urls"]})
        terminal = await done(loop.jobs, job["id"])
        assert terminal["status"] == "failed" and "actual reading question" in terminal["error"]
        assert len(loop.store.events("web.started")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_recipient_case_alias_keeps_final_text_and_atomic_attachments(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("worker")
    loop.agents.create(actor.agent, "sol", "Bounded work", principal=Actor("astra"))
    text = "---\ntarget: ASTRA\n---\nExact final-field text."
    turn(loop.store, actor, "turn-case", text)
    loop.save_turn(loop.turn("turn-case"), input_ids=[], status="completed")
    path = loop.agents.path(actor) / "work/evidence.txt"
    path.write_text("Exact evidence")
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            actor,
            "send_message",
            {"recipient": " Astra ", "additional_content": {"files": [str(path)]}},
            turn="turn-case",
        )
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        (packet,) = loop.messages.pending("ASTRA")
        assert packet["recipient"] == "astra"
        assert loop.store.read(packet["body"]).decode() == text
        assert loop.store.read(packet["attachments"][0]["source"]) == b"Exact evidence"
        await loop.delivery.publish_message(actor, job, {"recipient": "aStRa"})
        assert len(loop.messages.pending("astra")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_explicit_context_recipient_alias_does_not_schedule_a_duplicate_send(tmp_path):
    provider = Scripted(
        {
            "status": "completed",
            "output": [
                call("send_message", {"recipient": "Astra"}, "send"),
                final("---\ntarget: ASTRA\ndisposition: stage\n---\nA context note."),
            ],
        }
    )
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.models.grant(1)
    loop.messages.deliver(
        "system",
        "terra-astra",
        "Check context",
        message_id="context-check",
        kind="context_request",
        metadata={"context_for": "astra", "request_id": "context-check", "original_ids": []},
    )
    await loop.jobs.start()
    try:
        await loop.advance(Actor("terra-astra"), loop.ready(Actor("terra-astra")))
        jobs = [j for j in loop.jobs.states() if j["name"] == "send_message"]
        assert len(jobs) == 1
        assert (await done(loop.jobs, jobs[0]["id"]))["status"] == "completed"
        assert len(loop.messages.pending("astra")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_case_aliases_are_unambiguous_and_identity_creation_cannot_shadow_reserved_names(tmp_path):
    loop = Loop(tmp_path, Scripted())
    for name in ("ASTRA", "User", "TERRA-something"):
        with pytest.raises(ValueError):
            loop.agents.create(
                name, "sol", "Should not shadow a reserved identity", principal=Actor("astra")
            )
    original = loop.agents.create("Team", "sol", "Owner", principal=Actor("astra"))
    with pytest.raises(ValueError, match="case"):
        loop.agents.create("team", "sol", "Other", principal=Actor("astra"))
    assert loop.messages.canonical("TEAM") == "Team"
    # A legacy case collision is retained, never guessed or silently renamed.
    loop.store.event(
        "agent.created", "team", {**original, "id": "team"}, key="legacy-case-collision"
    )
    assert loop.messages.canonical("Team") == "Team" and loop.messages.canonical("team") == "team"
    with pytest.raises(ValueError, match="Ambiguous"):
        loop.messages.canonical("TEAM")
    with pytest.raises(ValueError, match="Unknown agent"):
        loop.messages.inbox("NotAnAlias")
    loop.store.close()
