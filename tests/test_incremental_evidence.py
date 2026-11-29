"""Evidence availability is independent of inference wakes and final job settlement."""

import asyncio
import json

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_models_context import Scripted, reply


@pytest.mark.parametrize("scope", ["astra", "terra-astra"])
async def test_unread_updates_stay_idle_then_join_the_next_evidence_turn(tmp_path, scope):
    provider = Scripted(reply(""))
    loop = Loop(tmp_path, provider)
    actor = Actor(scope)
    loop.models.grant(1)
    job = loop.jobs.submit(actor, "search", {"query": "fixture"})
    try:
        for index in range(3):
            result = await loop.delivery.publish_result(
                actor,
                job,
                {
                    "key": f"capture-{index}",
                    "notify": False,
                    "value": {"status": "captured", "reader_status": "unread", "source": index},
                },
            )
            assert result["status"] == "published" and not result["woke"]
        assert len(loop.messages.pending(actor)) == 3 and not loop.ready(actor)
        assert not any(loop.needs_attention(p) for p in loop.messages.pending(actor))
        for index in range(2):
            await loop.delivery.publish_result(
                actor,
                job,
                {"key": f"evidence-{index}", "value": {"summary": f"New evidence {index}"}},
            )
        ready = loop.ready(actor)
        assert len(ready) == 5  # All pending facts form one actual model turn.
        await loop.advance(actor, ready)
        assert len(provider.requests) == 1 and not loop.ready(actor)
        authoring = json.dumps(provider.requests[0]["input"])
        assert all(f"New evidence {i}" in authoring for i in range(2))
        assert "unread" in authoring and len(loop.store.events("message.consumed")) == 5
    finally:
        loop.store.close()


async def test_staged_updates_do_not_hide_new_terra_request_or_owner_instruction(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        terra = Actor("terra-astra")
        job = loop.jobs.submit(terra, "search", {"query": "old context"})
        await loop.delivery.publish_result(
            terra, job, {"key": "capture", "notify": False, "value": {"summary": "Unread"}}
        )
        loop.messages.deliver("astra", terra.scope, "New specific question", message_id="new")
        assert [p["id"] for p in loop.ready(terra)] == ["new"]
        loop.messages.deliver(
            "user", "astra", "Corrected task", message_id="owner", metadata={"attention": False}
        )
        assert [p["id"] for p in loop.ready(Actor("astra"))] == ["owner"]
    finally:
        loop.store.close()


async def test_non_waking_publication_recovers_frozen_files_and_notification_policy(
    tmp_path, monkeypatch
):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    path = loop.agents.path(actor) / "work/captured.txt"
    path.write_text("Original captured bytes")
    job = loop.jobs.submit(actor, "search", {"query": "fixture"})
    deliver = loop.messages.deliver

    def interrupted(*args, **kwargs):
        raise RuntimeError("Publication interrupted")

    monkeypatch.setattr(loop.delivery.messages, "deliver", interrupted)
    try:
        with pytest.raises(RuntimeError, match="interrupted"):
            await loop.delivery.publish_result(
                actor,
                job,
                {
                    "key": "capture",
                    "notify": False,
                    "value": {"reference_files": [str(path)], "reader_status": "unread"},
                },
            )
        path.write_text("Later changed bytes")
        monkeypatch.setattr(loop.delivery.messages, "deliver", deliver)
        await loop.delivery.recover_progress()
        await loop.delivery.recover_progress()
        (package,) = loop.messages.pending(actor)
        assert not loop.ready(actor) and package["metadata"]["attention"] is False
        assert any(
            loop.store.read(a["source"]) == b"Original captured bytes"
            for a in package["attachments"]
        )
        assert not any(
            loop.store.read(a["source"]) == b"Later changed bytes" for a in package["attachments"]
        )
        assert all(a.get("expose") == "reference" for a in package["attachments"][1:])
        assert len(loop.store.events("job.progress_delivered")) == 1
        child = loop.jobs.submit(actor, "search", {"query": "nested"}, parent=job["id"], wake=False)
        result = await loop.delivery.publish_result(
            actor,
            child,
            {"key": "capture", "notify": False, "value": {"summary": "Nested capture"}},
        )
        assert result["status"] == "recorded" and not result["woke"]
        assert len(loop.messages.pending(actor)) == 1
    finally:
        loop.store.close()


async def test_updates_arriving_during_a_turn_wait_for_one_followup_turn(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if len(self.requests) == 1:
                entered.set()
                await release.wait()
            return reply(""), []

    provider = Provider()
    loop = Loop(tmp_path, provider)
    loop.models.grant(2)
    actor = Actor("astra")
    job = loop.jobs.submit(actor, "search", {"query": "fixture"})
    loop.messages.deliver("system", "astra", "Consider available evidence", message_id="initial")
    first = asyncio.create_task(loop.advance(actor, loop.ready(actor)))
    try:
        await entered.wait()
        for index in range(4):
            await loop.delivery.publish_result(
                actor, job, {"key": f"source-{index}", "value": {"summary": f"Update {index}"}}
            )
        assert len(provider.requests) == 1
        release.set()
        await first
        ready = loop.ready(actor)
        assert len(ready) == 4
        await loop.advance(actor, ready)
        assert len(provider.requests) == 2 and not loop.ready(actor)
        assert all(f"Update {i}" in json.dumps(provider.requests[1]["input"]) for i in range(4))
    finally:
        release.set()
        await first
        loop.store.close()
