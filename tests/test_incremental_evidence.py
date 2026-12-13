"""Evidence availability is independent of inference wakes and final job settlement."""

from test_models_context import scripted_response

import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.context import Context
from bloom_safari.service import BrowserService
from test_delivery import done
from test_models_context import Scripted, reply
from test_search_flow import Pages, read_reply, until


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
            return scripted_response(request, reply("")), []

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


async def test_real_loop_streams_later_sources_and_batches_while_owner_is_busy(tmp_path):
    entered = {str(i): asyncio.Event() for i in range(1, 5)}
    release = {str(i): asyncio.Event() for i in range(1, 5)}
    owner_entered, owner_release = asyncio.Event(), asyncio.Event()
    owner_inputs = []

    class Browser(Pages):
        async def capture(self, url, destination, **geometry):
            page = await super().capture(url, destination, **geometry)
            page["text"] += "Unique validated fact " + url.rsplit("/", 1)[-1] + "\n"
            return page

    class Provider(Scripted):
        async def generate(self, request):
            if request["model"] == "gpt-6-luna":
                metadata = json.loads(request["input"][0]["content"][1]["text"])
                number = metadata["context"]["url"].rsplit("/", 1)[-1]
                entered[number].set()
                await release[number].wait()
                return read_reply(request, summary="Unique validated fact " + number)
            if request["model"].endswith("terra"):
                return reply(
                    "---\ndisposition: deliver\n---\nUseful partial evidence is ready."
                ), []
            owner_inputs.append(request)
            if len(owner_inputs) == 1:
                owner_entered.set()
                await owner_release.wait()
            return scripted_response(request, reply("")), []

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    loop.models.grant(10)  # Four readers, three owner turns and their timing reviews.
    loop.services["safari"] = BrowserService(loop.store, Browser)
    job = loop.jobs.submit(
        Actor("astra"),
        "search",
        {"query": "fixture", "urls": [f"https://example.test/{i}" for i in range(1, 5)]},
    )
    runner = asyncio.create_task(loop.run(seconds=10))

    async def wait(condition):
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    try:
        await wait(lambda: all(e.is_set() for e in entered.values()))
        captures = loop.messages.pending("astra")
        # Candidate availability joins captured-but-unread sources without a wake.
        assert len(captures) == 5 and not owner_inputs and not loop.ready(Actor("astra"))
        for packet in captures:
            content = json.dumps(Context(loop.store).content(packet))
            assert "unread" in content and "Unique validated fact" not in content
            assert not any(
                p["type"] == "input_image" for p in Context(loop.store).content(packet)["content"]
            )
            for item in packet["attachments"]:
                assert loop.delivery.path(
                    Actor("astra"), item["source_id"]
                ).read_bytes() == loop.store.read(item["source"])
        release["1"].set()
        await asyncio.wait_for(owner_entered.wait(), 5)
        assert loop.jobs.get(job["id"])["status"] == "running"
        release["2"].set()
        release["3"].set()
        await wait(
            lambda: (
                sum(e["data"].get("notify", True) for e in loop.store.events("job.progress")) == 3
            )
        )
        assert len(owner_inputs) == 1 and not release["4"].is_set()
        owner_release.set()
        await wait(lambda: len(owner_inputs) == 2)
        text = json.dumps(owner_inputs[1]["input"])
        assert "Unique validated fact 2" in text and "Unique validated fact 3" in text
        assert "Unique validated fact 4" not in text
        assert loop.jobs.get(job["id"])["status"] == "running"
        release["4"].set()
        await asyncio.wait_for(runner, 10)
        result = loop.store.json(loop.jobs.get(job["id"])["result"])
        assert len(result["selected"]) == 4 and result["capture_complete"]
        assert len(owner_inputs) == 3 and not loop.messages.pending("astra")
        starts = loop.store.events("model.started")
        assert sum(e["data"]["profile"] != "terra" for e in starts) == 7
        assert sum(e["data"]["profile"] == "terra" for e in starts) == 3
        assert not loop.store.events("context.requested")
    finally:
        for event in release.values():
            event.set()
        owner_release.set()
        loop.stopping = True
        await runner
        loop.store.close()


async def test_duplicate_evidence_does_not_emit_another_wake_while_last_reader_waits(tmp_path):
    releases = {str(i): asyncio.Event() for i in range(1, 4)}
    entered = set()

    class Provider(Scripted):
        async def generate(self, request):
            metadata = json.loads(request["input"][0]["content"][1]["text"])
            number = metadata["context"]["url"].rsplit("/", 1)[-1]
            entered.add(number)
            await releases[number].wait()
            return read_reply(request)

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    loop.models.grant(3)
    loop.services["safari"] = BrowserService(loop.store, Pages)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            Actor("astra"),
            "search",
            {"query": "fixture", "urls": [f"https://example.test/{i}" for i in range(1, 4)]},
        )
        await until(loop, lambda: len(entered) == 3)
        releases["1"].set()
        await until(
            loop,
            lambda: any(e["data"].get("notify", True) for e in loop.store.events("job.progress")),
        )
        releases["2"].set()
        await until(
            loop,
            lambda: (
                sum(
                    j["name"] == "extract" and j["status"] == "completed"
                    for j in loop.jobs.states()
                )
                == 2
            ),
        )
        assert sum(e["data"].get("notify", True) for e in loop.store.events("job.progress")) == 1
        assert loop.jobs.get(job["id"])["status"] == "running"
        releases["3"].set()
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        result = loop.store.json(loop.jobs.get(job["id"])["result"])
        assert len(result["selected"]) == 1 and len(result["candidates"]) == 3
    finally:
        for event in releases.values():
            event.set()
        await loop.jobs.close()
        loop.store.close()


async def test_equal_attachment_bytes_keep_distinct_source_provenance(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    job = loop.jobs.submit(actor, "search", {"query": "fixture"})
    work = loop.agents.path(actor) / "work"
    try:
        records = []
        for directory in ("source-a", "source-b"):
            path = work / directory / "image.png"
            path.parent.mkdir()
            path.write_bytes(b"identical retained image")
            args = {"path": str(path), "reference": True}
            record = await loop.delivery.attach_file(actor, job, args)
            assert await loop.delivery.attach_file(actor, job, args) == record
            records.append(record)
        assert records[0]["id"] != records[1]["id"]
        assert records[0]["source_id"] == records[1]["source_id"]
        provenance = [loop.store.by_key(r["id"])["data"]["provenance"]["path"] for r in records]
        assert provenance == [
            str(work / directory / "image.png") for directory in ("source-a", "source-b")
        ]
    finally:
        loop.store.close()
