import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory import Memory, Records, Repository
from bloom41.memory_history import MemoryHistory
from test_delivery import done
from test_executable_explain import batch, entry
from test_memory import receive
from test_memory_views import retain
from test_models_context import Scripted, reply
from test_task_memory_scopes import team


def setup(path):
    loop = Loop(path, Scripted(), memory_format="semantic", trusted_tools=sys.platform != "darwin")
    astra, lead, peer, task = team(loop)
    return loop, astra, lead, peer, task


def work(loop, lead, task):
    memory, repo = Memory(loop.store), Repository(loop.store, "lead")
    first = memory.publish(
        lead,
        "lead",
        repo.version()["revision"],
        [
            {
                "record": {
                    "title": "Answer the whole question",
                    "details": "Two mechanisms remain.",
                    "criteria": "Account for both, including their limits.",
                }
            }
        ],
        operation="parent",
        task=task,
    )
    parent = first["files"][0]
    parent_id = Records.parse(memory.read(lead, "lead", parent)["text"])[0]["id"]
    second = memory.publish(
        lead,
        "lead",
        first["revision"],
        [
            {
                "record": {
                    "title": "Check the first mechanism",
                    "details": "One check is complete.",
                    "criteria": "Verify its qualification.",
                    "parent": parent_id,
                }
            },
            {
                "record": {
                    "kind": "claim",
                    "title": "A conditional finding",
                    "details": "It applies only in setting A.",
                    "justification": "Original evidence retains that limit.",
                    "status": "supported",
                }
            },
        ],
        operation="children",
        task=task,
    )
    return parent, *second["files"], second["revision"]


def payload(child):
    return {
        "episode": "Checked one mechanism. Its qualification remains; the larger question is open.",
        "event": "A bounded check completed while parent work continued",
        "lessons": [
            {
                "title": "Keep the parent question owned",
                "scope": "Multi-part investigations",
                "text": "Completing one check does not settle the broader question.",
            }
        ],
        "completed": [child],
        "references": ["Original evidence remains in DRAM."],
    }


def test_closeout_keeps_open_parent_current_claim_and_exact_prior_task_detail(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    try:
        parent, child, claim, revision = work(loop, lead, task)
        memory, history = Memory(loop.store), MemoryHistory(loop.store)
        old = memory.read(lead, "lead", child)["text"]
        result = history.closeout(
            lead, "lead", revision, task, payload(child), operation="closeout"
        )
        assert result["status"] == "published" and len(result["lessons"]) == 1
        assert Records.parse(memory.read(lead, "lead", parent)["text"])[0]["status"] == "open"
        assert Records.parse(memory.read(lead, "lead", claim)["text"])[0]["status"] == "supported"
        meta, body = Records.parse(memory.read(lead, "lead", child)["text"])
        assert meta["status"] == "retired" and "Verify its qualification." in body
        assert result["episode"] in body and revision in body
        assert memory.read(lead, "lead", child, revision)["text"] == old
        episode = memory.read(lead, "lead", result["episode"])["text"]
        assert "larger question is open" in episode and "DRAM" in episode
        lesson = memory.read(lead, "lead", result["lessons"][0])["text"]
        assert "Multi-part investigations" in lesson and result["episode"] in lesson
        assert all(path.endswith(".md") for path in Repository(loop.store, "lead").paths())
        assert (
            history.closeout(lead, "lead", revision, task, payload(child), operation="closeout")
            == result
        )
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_closeout_does_not_archive_claims_or_publish_another_owners_private_history(tmp_path):
    loop, astra, lead, peer, task = setup(tmp_path)
    try:
        _, child, claim, revision = work(loop, lead, task)
        history = MemoryHistory(loop.store)
        for actor in (astra, peer):
            with pytest.raises(PermissionError):
                history.closeout(
                    actor,
                    "lead",
                    revision,
                    task,
                    payload(child),
                    operation="forbidden-" + actor.scope,
                )
        with pytest.raises(ValueError, match="preserve claims"):
            history.closeout(
                lead, "lead", revision, task, payload(claim), operation="claim-retirement"
            )
        assert Repository(loop.store, "lead").version()["revision"] == revision
    finally:
        loop.store.close()


def test_completed_git_closeout_recovers_its_acknowledgment_without_duplicate_versions(
    tmp_path, monkeypatch
):
    loop, _, lead, _, task = setup(tmp_path)
    _, child, _, revision = work(loop, lead, task)
    event = loop.store.event

    def interrupt(kind, *args, **kwargs):
        if kind == "memory.closed_out":
            raise RuntimeError("Exit after Git publication")
        return event(kind, *args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(loop.store, "event", interrupt)
            with pytest.raises(RuntimeError, match="Exit after"):
                MemoryHistory(loop.store).closeout(
                    lead, "lead", revision, task, payload(child), operation="closeout"
                )
        count = len(loop.store.events("memory.published", "lead"))
        loop.store.close()
        loop = Loop(tmp_path, Scripted())
        assert loop.store.by_key("memory-closed-out:closeout")
        assert len(loop.store.events("memory.published", "lead")) == count
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_real_closeout_tool_requires_no_separate_summary_or_approval_turn(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    _, child, _, revision = work(loop, lead, task)
    loop.models.provider.result = {
        "status": "completed",
        "output": [
            batch(
                entry(
                    "memory",
                    operation="closeout",
                    revision=revision,
                    changes=[payload(child)],
                    notify=False,
                )
            )
        ],
    }
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        await loop.advance(lead, [loop.package("lead-assignment")])
        job = next(j for j in loop.jobs.states() if j["name"] == "memory")
        result = await done(loop.jobs, job["id"])
        assert result["status"] == "completed", result
        body = loop.store.json(result["result"])
        assert body["status"] == "published" and body["attention"] is False
        assert len(loop.models.provider.requests) == 1
        assert body["episode"].startswith("L3/" + task + "/")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_compaction_publishes_history_and_lessons_with_the_same_owner_purchase(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    try:
        work(loop, lead, task)
        receive(
            loop,
            lead,
            "astra",
            "Literal direction: retain the original qualification.",
            "direction",
        )
        loop.context.append(
            lead, [{"type": "reasoning", "encrypted_content": "opaque fixture"}], key="opaque"
        )
        request, _ = loop.context.request(lead, [], task=task)
        retain(loop, lead, request, "memory-exposure")
        loop.models.provider.result = reply(
            "## Working memo\nRetain the qualified finding and the open parent question.\n\n## Recent event\nChecked one condition without closing the broader question.\n\n## Reusable lessons\nFor comparable multi-part tasks, retain the original condition and unfinished parent question."
        )
        loop.models.grant(1)
        assert await loop.context.compact(lead, loop.models, force=True)
        snap = loop.context.snapshot(lead)["data"]
        history = snap["semantic_history"]
        assert len(loop.models.provider.requests) == 1
        assert len(history["lessons"]) == 1
        assert "Literal direction: retain" in json.dumps(loop.context.history(lead))
        assert "Semantic history saved" in json.dumps(loop.context.history(lead))
        episode = Memory(loop.store).read(lead, "lead", history["episode"])["text"]
        assert "qualified finding" in episode and "opaque fixture" not in episode
        assert "opaque fixture" in json.dumps(loop.store.json(snap["original"]))
        assert history["retired"] == []
        assert loop.store.by_key(
            "compaction-adoption:" + snap["approval"].removeprefix("model-completed:")
        )
    finally:
        loop.store.close()


async def test_compaction_reuses_published_history_after_snapshot_adoption_interruption(
    tmp_path, monkeypatch
):
    loop = Loop(
        tmp_path,
        Scripted(reply("A memo with the exact outstanding question.")),
        memory_format="semantic",
    )
    actor = Actor("astra")
    loop.models.grant(1)
    receive(loop, actor, "user", "Preserve this exact outstanding question", "question")
    original = loop.store.event

    def interrupt(kind, *args, **kwargs):
        if kind == "context.snapshot" and args[1].get("approval"):
            raise RuntimeError("Exit before snapshot adoption")
        return original(kind, *args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(loop.store, "event", interrupt)
            with pytest.raises(RuntimeError, match="Exit before"):
                await loop.context.compact(actor, loop.models, force=True)
        publications = len(loop.store.events("memory.published"))
        assert await loop.context.compact(actor, loop.models, force=True)
        assert len(loop.models.provider.requests) == 1
        assert len(loop.store.events("memory.published")) == publications
        assert "Preserve this exact outstanding question" in json.dumps(loop.context.history(actor))
    finally:
        loop.store.close()


async def test_history_publication_failure_retains_context_and_reuses_completed_memo(
    tmp_path, monkeypatch
):
    loop = Loop(
        tmp_path,
        Scripted(reply("Keep the real instruction and unresolved work.")),
        memory_format="semantic",
    )
    actor = Actor("astra")
    loop.models.grant(1)
    receive(loop, actor, "user", "Do not lose this instruction", "question")
    before = loop.context.history(actor)
    try:
        with monkeypatch.context() as patch:

            def unavailable(*args, **kwargs):
                raise OSError("Temporary private-memory storage failure")

            patch.setattr(MemoryHistory, "closeout", unavailable)
            assert not await loop.context.compact(actor, loop.models, force=True)
        assert loop.context.history(actor) == before
        assert await loop.context.compact(actor, loop.models, force=True)
        assert len(loop.models.provider.requests) == 1
        assert "Do not lose this instruction" in json.dumps(loop.context.history(actor))
    finally:
        loop.store.close()
