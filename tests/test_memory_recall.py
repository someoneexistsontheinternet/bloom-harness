import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory import Memory, Repository
from bloom41.models import ModelFailure
from bloom41.tasks import Tasks
from test_delivery import done
from test_memory_views import retain
from test_models_context import Scripted, reply
from test_semantic_memory_views import reading


def setup(path, provider=None):
    loop = Loop(
        path,
        provider or Scripted(reply("[note1]")),
        memory_format="semantic",
        trusted_tools=sys.platform != "darwin",
    )
    astra, lead, peer = Actor("astra"), Actor("lead"), Actor("peer")
    for actor in (lead, peer):
        loop.agents.create(actor.agent, "sol", "Investigate orchards", principal=astra)
    for sender, actor, ident in [
        ("user", astra, "question"),
        ("astra", lead, "lead-question"),
        ("astra", peer, "peer-question"),
    ]:
        loop.messages.deliver(
            sender,
            actor.scope,
            "Compare orchard yields with climate qualifications.",
            message_id=ident,
            metadata={"origin": "question"} if sender != "user" else {},
        )
        task = Tasks(loop.store).register(actor, [loop.package(ident)], "question")
    return loop, astra, lead, peer, task


def notes(loop, actor, number=2, *, text="Orchard yields require the climate qualification."):
    memory, repo = Memory(loop.store), Repository(loop.store, actor.agent)
    return memory.publish(
        actor,
        actor.agent,
        repo.version()["revision"],
        [
            {"path": f"L2/lessons/orchard-{i}.md", "text": text + f" Setting {i}."}
            for i in range(number)
        ],
        operation="notes-" + actor.scope,
    )


async def test_empty_unrelated_and_single_match_recall_need_no_purchase(tmp_path):
    loop, _, lead, peer, task = setup(tmp_path)
    try:
        first = await loop.memory_recall.run(lead, {"id": "one"}, task, loop.models)
        assert first["status"] == "no_match" and not first["wake"]
        notes(loop, peer, 1)
        second = await loop.memory_recall.run(peer, {"id": "two"}, task, loop.models)
        assert second["status"] == "local" and len(second["notes"]) == 1
        assert "climate qualification" in second["notes"][0]["text"]
        assert not loop.store.events("model.started")
        # Publication later in this same task is not a new entry-recall purchase.
        notes(loop, lead)
        assert (await loop.memory_recall.run(lead, {"id": "three"}, task, loop.models)) == first
    finally:
        loop.store.close()


async def test_independent_owners_with_fork_and_restart_reuse(tmp_path):
    loop, _, lead, peer, task = setup(tmp_path)
    notes(loop, lead)
    notes(loop, peer)
    loop.models.grant(2)
    try:
        results = await asyncio.gather(
            loop.memory_recall.run(lead, {"id": "one"}, task, loop.models),
            loop.memory_recall.run(peer, {"id": "two"}, task, loop.models),
        )
        assert {value["status"] for value in results} == {"selected"}
        assert len(loop.store.events("model.started")) == 2
        purchase = loop.store.events("model.started")[0]["data"]
        assert purchase["purpose"] == "memory_recall" and purchase["origin"] == "question"
        request = loop.store.json(purchase["request"])
        assert request["max_output_tokens"] == 2048 and request["tools"] == []
        assert "peer/" not in json.dumps(request)
        request, tools = loop.context.request(lead, [], task=task)
        loop.save_turn({"id": "seed", "scope": "lead", "origin": "question", "status": "completed"})
        branch = loop.agents.fork(
            lead,
            "branch-recall",
            {"request": loop.store.put(request), "tools": tools, "turn": "seed"},
            "Check qualifications",
        )
        same = await loop.memory_recall.run(branch, {"id": "fork"}, task, loop.models)
        assert same["notes"] == results[0]["notes"]
        assert len(loop.store.events("model.started")) == 2
    finally:
        loop.store.close()
    resumed = Loop(tmp_path, Scripted(), memory_format="semantic")
    try:
        again = await resumed.memory_recall.run(lead, {"id": "restart"}, task, resumed.models)
        assert again["notes"] == results[0]["notes"] and not resumed.models.provider.requests
    finally:
        resumed.store.close()


@pytest.mark.parametrize("failure", ["invalid", "overload", "timeout"])
async def test_failed_selection_uses_local_notes_without_new_attempt(tmp_path, failure):
    class Failed(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if failure == "overload":
                raise ModelFailure(
                    "Explicit busy fixture", code="server_is_overloaded", uncertain=False
                )
            if failure == "timeout":
                await asyncio.sleep(1)
            return reply("[invented-note]"), []

    loop, _, lead, _, task = setup(tmp_path, Failed())
    notes(loop, lead)
    loop.models.grant(2)
    loop.memory_recall.seconds = 0.01 if failure == "timeout" else 45
    try:
        first = await loop.memory_recall.run(lead, {"id": "one"}, task, loop.models)
        assert first["status"] == "local_fallback" and first["error"] and len(first["notes"]) == 2
        assert await loop.memory_recall.run(lead, {"id": "two"}, task, loop.models) == first
        assert len(loop.models.provider.requests) == 1 and not loop.store.events("model.retry")
        assert not loop.store.events("reader.review_requested")
    finally:
        loop.store.close()


async def test_completed_purchase_recovers_after_missing_selection_receipt(tmp_path, monkeypatch):
    loop, _, lead, _, task = setup(tmp_path)
    notes(loop, lead)
    loop.models.grant(1)
    try:
        original = loop.memory_recall.finish
        with monkeypatch.context() as patch:

            def interrupt(*args, **kwargs):
                raise OSError("Exit before recall acknowledgment")

            patch.setattr(loop.memory_recall, "finish", interrupt)
            with pytest.raises(OSError):
                await loop.memory_recall.run(lead, {"id": "one"}, task, loop.models)
        assert loop.memory_recall.finish == original
        result = await loop.memory_recall.run(lead, {"id": "one"}, task, loop.models)
        assert result["status"] == "selected" and len(loop.models.provider.requests) == 1
    finally:
        loop.store.close()


async def test_restart_adopts_completed_selection_without_restarting_worker_purchase(
    tmp_path, monkeypatch
):
    loop, _, lead, _, task = setup(tmp_path)
    notes(loop, lead)
    loop.models.grant(1)
    try:
        with monkeypatch.context() as patch:

            def interrupt(*args, **kwargs):
                raise OSError("Exit before memory acknowledgment")

            patch.setattr(loop.memory_recall, "finish", interrupt)
            with pytest.raises(OSError):
                await loop.memory_recall.run(lead, {"id": "old-worker"}, task, loop.models)
    finally:
        loop.store.close()
    resumed = Loop(tmp_path, Scripted(), memory_format="semantic")
    try:
        result = await resumed.memory_recall.run(
            lead, {"id": "after-restart"}, task, resumed.models
        )
        assert result["status"] == "selected" and len(result["notes"]) == 1
        assert not resumed.models.provider.requests
        assert len(resumed.store.events("model.started")) == 1
    finally:
        resumed.store.close()


async def test_complete_request_bound_keeps_local_retrieval_and_spends_no_allowance(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    try:
        notes(loop, lead)
        loop.memory_recall.request_tokens = 1
        result = await loop.memory_recall.run(lead, {"id": "bounded"}, task, loop.models)
        assert result["status"] == "local_input_bound" and result["notes"]
        assert not loop.store.events("model.started")
        assert not loop.store.events("memory.recall_purchase")
    finally:
        loop.store.close()


async def test_recalled_notes_follow_corrections_and_deletion_in_actual_context(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    notes(loop, lead, 1)
    memory, repo = Memory(loop.store), Repository(loop.store, "lead")
    try:
        result = await loop.memory_recall.run(lead, {"id": "recall"}, task, loop.models)
        path = result["notes"][0]["path"]
        first, _ = loop.context.request(lead, [], task=task)
        assert "climate qualification" in json.dumps(first)
        retain(loop, lead, first, "first")
        for index, value in enumerate(
            ["Corrected orchard finding: climate evidence was withdrawn.", None]
        ):
            memory.publish(
                lead,
                "lead",
                repo.version()["revision"],
                [{"path": path, "text": value}],
                operation="edit-" + str(index),
            )
            request, _ = loop.context.request(lead, [], task=task)
            known = loop.context.memories.seen(request["input"])["lead/" + path]
            assert (loop.store.read(known["source"]).decode() if known["source"] else None) == value
            retain(loop, lead, request, "edit-" + str(index))
        assert (await loop.memory_recall.run(lead, {"id": "again"}, task, loop.models))[
            "notes"
        ] == []
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_recall_worker_runs_beside_pending_owner_and_preserves_task_origin(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    notes(loop, lead)
    loop.models.grant(1)
    loop.save_turn(
        {
            "id": "pending-owner",
            "agent": "lead",
            "branch": None,
            "scope": "lead",
            "status": "prepared",
            "origin": "question",
            "task": task,
            "input_ids": [],
        }
    )
    try:
        loop.memory_recall.schedule(lead, task, "pending-owner", loop.jobs)
        loop.memory_recall.schedule(lead, task, "pending-owner", loop.jobs)
        jobs = [job for job in loop.jobs.states() if job["name"] == "memory_recall"]
        assert len(jobs) == 1 and jobs[0]["turn"] is None and loop.admit_job(jobs[0])
        await loop.jobs.start()
        await done(loop.jobs, jobs[0]["id"])
        await loop.notify_jobs()
        assert loop.jobs.get(jobs[0]["id"])["status"] == "completed"
        result = next(
            row["data"]
            for row in loop.store.events("message.prepared")
            if row["data"]["sender"] == "tool:memory_recall"
        )
        assert result["metadata"]["origin"] == "question" and result["recipient"] == "lead"
        request, _ = loop.context.request(lead, [loop.package(result["id"])], task=task)
        assert (
            json.dumps(request).count(
                "Orchard yields require the climate qualification. Setting 0."
            )
            == 1
        )
        assert loop.turn("pending-owner")["status"] == "prepared"
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_explicit_memory_snapshot_transfers_public_evidence_and_markdown_view(tmp_path):
    loop, astra, lead, _, task = setup(tmp_path)
    try:
        ref, source = reading(loop, lead, "Original orchard evidence with qualification")
        notes(loop, lead, 1, text="Orchard yield is qualified. See source:" + ref)
        value = loop.context.memories.read_result(lead, "lead", "L2/lessons/orchard-0.md")
        assert "source:" + ref in value["reference_files"]
        job = loop.jobs.submit(
            lead, "memory", {"operation": "read", "path": value["path"]}, job_id="snapshot"
        )
        item = await loop.delivery.attach_value(lead, job, {"name": "lesson.json", "value": value})
        attachments = [
            loop.store.by_key(ident)["data"] for ident in [item["id"], *item.get("related", [])]
        ]
        loop.messages.deliver(
            "lead",
            "astra",
            "Consider this qualified lesson.",
            message_id="snapshot-message",
            attachments=attachments,
            metadata={"origin": "question"},
        )
        request, _ = loop.context.request(astra, [loop.package("snapshot-message")], task=task)
        assert "Memory lead/L2/lessons/orchard-0.md" in json.dumps(request)
        assert (
            loop.delivery.path(astra, source).read_text()
            == "Original orchard evidence with qualification"
        )
        with pytest.raises(PermissionError):
            Memory(loop.store).read(astra, "lead", value["path"])
    finally:
        loop.store.close()


async def test_recall_locally_stops_oversized_stream_when_wire_limit_is_removed(tmp_path):
    class Streaming(Scripted):
        def prepare(self, request):
            value = dict(request)
            value.pop("max_output_tokens", None)
            return value

        async def generate_stream(self, request, observe):
            self.requests.append(request)
            observe(
                {
                    "type": "response.output_text.delta",
                    "delta": " ".join(str(i) for i in range(6000)),
                }
            )
            raise AssertionError("Oversized output must stop before completion")

    loop, _, lead, _, task = setup(tmp_path, Streaming())
    notes(loop, lead)
    loop.models.grant(2)
    try:
        result = await loop.memory_recall.run(lead, {"id": "bounded-stream"}, task, loop.models)
        assert result["status"] == "local_fallback"
        assert len(loop.models.provider.requests) == 1 and not loop.store.events("model.retry")
        assert "max_output_tokens" not in loop.models.provider.requests[0]
        assert loop.store.events("model.failed")[0]["data"]["code"] == "reader_output_limit"
        assert loop.store.events("model.progress")[-1]["data"]["terminal"]
        assert (
            loop.store.events("model.started")[0]["data"]["reader_limits"]["output_tokens"] == 2048
        )
    finally:
        loop.store.close()


async def test_recall_scope_and_candidate_bounds_do_not_clip_notes_or_expose_other_owners(tmp_path):
    loop, _, lead, peer, task = setup(tmp_path)
    try:
        notes(loop, peer, 1, text="PRIVATE orchard notes")
        notes(loop, lead, 1, text="Orchard " * 100)
        loop.memory_recall.candidate_tokens = 10
        plan = loop.memory_recall.plan(lead, task)
        assert loop.store.json(plan["data"]["candidates"]) == []
        assert len(plan["data"]["skipped"]) == 1
        assert not loop.store.events("model.started")
        with pytest.raises(PermissionError):
            await loop.memory_recall.run(
                loop.agents.terra(lead), {"id": "terra"}, task, loop.models
            )
    finally:
        loop.store.close()


async def test_focused_queries_run_concurrently_reuse_unchanged_notes_and_keep_source_prefix(
    tmp_path,
):
    class Parallel(Scripted):
        def __init__(self):
            super().__init__()
            self.ready = asyncio.Event()

        async def generate(self, request):
            self.requests.append(request)
            if len(self.requests) >= 2:
                self.ready.set()
            await self.ready.wait()
            return reply("[note1]"), []

    loop, _, lead, _, task = setup(tmp_path, Parallel())
    notes(loop, lead)
    loop.models.grant(4)
    try:
        first, second = await asyncio.wait_for(
            asyncio.gather(
                loop.memory_recall.run(lead, {"id": "one"}, task, loop.models, "orchard climate"),
                loop.memory_recall.run(lead, {"id": "two"}, task, loop.models, "orchard yield"),
            ),
            2,
        )
        assert first["status"] == second["status"] == "selected"
        requests = loop.models.provider.requests
        assert len(requests) == 2
        assert requests[0]["instructions"] == requests[1]["instructions"]
        assert (
            requests[0]["input"][0]["content"].split("\n\nTask:")[0]
            == requests[1]["input"][0]["content"].split("\n\nTask:")[0]
        )
        assert (
            await loop.memory_recall.run(lead, {"id": "same"}, task, loop.models, "orchard climate")
            == first
        )
        memory, repo = Memory(loop.store), Repository(loop.store, "lead")
        memory.publish(
            lead,
            "lead",
            repo.version()["revision"],
            [{"path": f"L1/{task}/update.md", "text": "Routine plan change"}],
            operation="l1-change",
            task=task,
        )
        await loop.memory_recall.run(lead, {"id": "same-l2"}, task, loop.models, "orchard climate")
        assert len(requests) == 2
        memory.publish(
            lead,
            "lead",
            repo.version()["revision"],
            [
                {
                    "path": "L2/lessons/orchard-0.md",
                    "text": "Corrected orchard climate qualification.",
                }
            ],
            operation="l2-change",
        )
        changed = await loop.memory_recall.run(
            lead, {"id": "changed-l2"}, task, loop.models, "orchard climate"
        )
        assert len(requests) == 3 and "Corrected" in changed["notes"][0]["text"]
        view, _ = loop.context.request(lead, [], task=task)
        assert "Corrected orchard climate qualification." in json.dumps(view)
        assert len(loop.store.events("memory.recall_purchase")) == 3
    finally:
        loop.store.close()
