import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.evidence import SearchResult
from bloom41.loop import Loop
from bloom41.memory import Memory, Repository
from test_delivery import done
from test_answer_context import answered, late
from test_memory_views import retain
from test_models_context import Scripted, reply
from test_task_memory_scopes import team
from bloom41.tasks import Tasks


def setup(path):
    loop = Loop(
        path,
        Scripted(),
        memory_format="semantic",
        evidence_view="used-markdown",
        trusted_tools=sys.platform != "darwin",
    )
    astra, lead, peer, task = team(loop)
    return loop, astra, lead, peer, task


def publish(loop, lead, task, *, justification="Retain the original qualification."):
    return Memory(loop.store).publish(
        lead,
        "lead",
        Repository(loop.store, "lead").version()["revision"],
        [
            {
                "record": {
                    "kind": "claim",
                    "title": "A useful inference",
                    "details": "\n".join(f"Relevant detail {n}." for n in range(80)),
                    "justification": justification,
                }
            }
        ],
        operation="claim",
        task=task,
    )


def frames(loop, request):
    return [
        part
        for part in request["input"]
        if part.get("role") == "developer"
        and isinstance(part.get("content"), str)
        and loop.context.memories.receipt(part["content"])
    ]


def test_shared_l1_updates_are_markdown_deltas_without_wakes_or_private_layer_dumps(tmp_path):
    loop, astra, lead, peer, task = setup(tmp_path)
    try:
        publication = publish(loop, lead, task)
        path = publication["files"][0]
        Memory(loop.store).publish(
            lead,
            "lead",
            publication["revision"],
            [{"path": "L2/private.md", "text": "PRIVATE LESSON"}],
            operation="private",
        )
        messages = len(loop.store.events("message.prepared"))
        first, _ = loop.context.request(astra, [], task=task)
        assert "PRIVATE LESSON" not in json.dumps(first)
        assert "Accepted memory (L2 files" not in first["input"][0]["content"]
        assert (
            len(frames(loop, first)) == 1
            and "## Justification" in frames(loop, first)[0]["content"]
        )
        retain(loop, astra, first, "first-memory-exposure")
        Memory(loop.store).publish(
            peer,
            "lead",
            Repository(loop.store, "lead").version()["revision"],
            [{"path": path, "record": {"status": "contested"}}],
            operation="contest",
            task=task,
        )
        second, _ = loop.context.request(astra, [], task=task)
        assert second["input"][: len(first["input"])] == first["input"]
        assert len(frames(loop, second)) == 2 and "```diff" in frames(loop, second)[-1]["content"]
        retain(loop, astra, second, "second-memory-exposure")
        repeated, _ = loop.context.request(astra, [], task=task)
        assert len(frames(loop, repeated)) == 2
        assert len(loop.store.events("message.prepared")) == messages
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_fork_restart_and_compaction_preserve_actual_memory_exposure(tmp_path):
    loop, _, lead, peer, task = setup(tmp_path)
    try:
        publication = publish(loop, lead, task)
        parent, definitions = loop.context.request(lead, [], task=task)
        loop.save_turn(
            {"id": "seed", "scope": lead.scope, "origin": "question", "status": "completed"}
        )
        branch = loop.agents.fork(
            lead,
            "branch-memory-view",
            {"request": loop.store.put(parent), "tools": definitions, "turn": "seed"},
            "Check the condition",
        )
        Memory(loop.store).publish(
            peer,
            "lead",
            publication["revision"],
            [{"path": publication["files"][0], "record": {"status": "supported"}}],
            operation="support",
            task=task,
        )
        child, _ = loop.context.request(branch, [], task=task)
        assert child["input"][: len(parent["input"])] == parent["input"]
        assert child["instructions"] == parent["instructions"]
        assert "```diff" in frames(loop, child)[-1]["content"]
        retain(loop, branch, child, "child-exposure")
        loop.store.close()
        loop = Loop(tmp_path, Scripted(reply("Preserve the qualified finding and open questions.")))
        again, _ = loop.context.request(branch, [], task=task)
        assert len(frames(loop, again)) == 2
        loop.models.grant(1)
        assert await loop.context.compact(branch, loop.models, force=True)
        rebuilt, _ = loop.context.request(branch, [], task=task)
        assert len(frames(loop, rebuilt)) == 1
        assert "status: supported" in frames(loop, rebuilt)[0]["content"]
        assert "```diff" not in frames(loop, rebuilt)[0]["content"]
        assert len(loop.models.provider.requests) == 1
    finally:
        loop.store.close()


def test_prepared_views_and_detached_diffs_do_not_claim_retained_exposure(tmp_path):
    loop, astra, lead, peer, task = setup(tmp_path)
    try:
        publication = publish(loop, lead, task)
        first, _ = loop.context.request(astra, [], task=task)
        Memory(loop.store).publish(
            peer,
            "lead",
            publication["revision"],
            [{"path": publication["files"][0], "record": {"status": "contested"}}],
            operation="contest",
            task=task,
        )
        unseen, _ = loop.context.request(astra, [], task=task)
        assert (
            len(frames(loop, unseen)) == 1 and "```diff" not in frames(loop, unseen)[0]["content"]
        )
        retain(loop, astra, first, "actually-retained-first")
        changed, _ = loop.context.request(astra, [], task=task)
        diff = frames(loop, changed)[-1]
        assert "```diff" in diff["content"]
        assert loop.context.memories.seen([diff]) == {}
        recovered = loop.context.memories.updates(astra, [diff], task)
        assert len(recovered) == 1 and "```diff" not in recovered[0]["content"]
    finally:
        loop.store.close()


@pytest.mark.parametrize("tool_name", ["memory", "read_file"])
async def test_complete_tool_reads_are_plain_markdown_and_not_repeated_as_updates(
    tmp_path, tool_name
):
    loop, _, lead, _, task = setup(tmp_path)
    publication = publish(loop, lead, task)
    path = publication["files"][0]
    await loop.jobs.start()
    try:
        args = (
            {"operation": "read", "path": path}
            if tool_name == "memory"
            else {"path": "memory/" + path}
        )
        job = loop.jobs.submit(lead, tool_name, args)
        state = await done(loop.jobs, job["id"])
        assert state["status"] == "completed", state
        await loop.notify_jobs()
        packets = [
            p for p in loop.messages.pending(lead) if p.get("metadata", {}).get("job") == job["id"]
        ]
        assert len(packets) == 1
        request, _ = loop.context.request(lead, packets, task=task)
        assert not frames(loop, request)
        texts = [
            p["text"]
            for item in request["input"]
            if isinstance(item.get("content"), list)
            for p in item["content"]
            if p.get("type") == "input_text"
        ]
        assert sum("## Justification" in text for text in texts) == 1
        assert any(text.startswith("Memory lead/L1/") for text in texts)
        assert "lead/" + path in loop.context.memories.seen(request["input"])
        assert not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_reference_only_or_historical_views_do_not_replace_current_memory(tmp_path):
    loop, astra, lead, peer, task = setup(tmp_path)
    try:
        publication = publish(loop, lead, task)
        path = publication["files"][0]
        value = loop.context.memories.read_result(astra, "lead", path)
        reference_only = {
            "role": "user",
            "content": json.dumps({"memory_view": value["memory_view"], "text": "Reference only"}),
        }
        assert loop.context.memories.seen([reference_only]) == {}
        Memory(loop.store).publish(
            peer,
            "lead",
            publication["revision"],
            [{"path": path, "record": {"status": "contested"}}],
            operation="contest",
            task=task,
        )
        current, _ = loop.context.request(astra, [], task=task)
        old = loop.context.memories.read_result(astra, "lead", path, publication["revision"])
        assert old["text"].startswith("Historical memory ")
        both = [*current["input"], {"role": "user", "content": json.dumps(old)}]
        assert loop.context.memories.updates(astra, both, task) == []
    finally:
        loop.store.close()


def reading(loop, owner, text):
    source = loop.store.put(text, "text/plain")
    loop.store.expose(source, loop.agents.path(owner))
    ident = "source:" + source["sha256"]
    result = SearchResult.create(
        "Check the condition",
        {"source_id": ident, "summary": "Qualified result", "reference_files": [ident]},
    )
    ref = loop.store.put(result.data)
    loop.store.expose(ref, loop.agents.path(owner), links=[ident])
    return loop.store.reference(ref), ident


def test_shared_claim_grants_saved_evidence_without_readers_or_extra_messages(tmp_path):
    loop, astra, lead, _, task = setup(tmp_path)
    try:
        ref, source = reading(loop, lead, "Exact public original")
        publish(loop, lead, task, justification="See source:" + ref)
        with pytest.raises(FileNotFoundError):
            loop.delivery.path(astra, ref)
        messages = len(loop.store.events("message.prepared"))
        request, _ = loop.context.request(astra, [], task=task)
        assert loop.delivery.path(astra, source).read_text() == "Exact public original"
        assert SearchResult.maybe(loop.delivery.path(astra, ref).read_bytes())
        assert "not fully available" not in json.dumps(request)
        assert len(loop.store.events("message.prepared")) == messages
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_missing_or_private_evidence_does_not_block_a_shared_note_or_get_forwarded(tmp_path):
    loop, astra, lead, _, task = setup(tmp_path)
    try:
        Memory(loop.store).publish(
            lead,
            "lead",
            Repository(loop.store, "lead").version()["revision"],
            [{"path": "L0.md", "text": "PRIVATE IDENTITY CONTENT"}],
            operation="private",
        )
        ref, _ = reading(loop, lead, "PRIVATE IDENTITY CONTENT")
        publish(loop, lead, task, justification="A source needs explicit sharing: source:" + ref)
        request, _ = loop.context.request(astra, [], task=task)
        assert "PRIVATE IDENTITY CONTENT" not in json.dumps(request)
        assert "not fully available" in json.dumps(request)
        with pytest.raises(FileNotFoundError):
            loop.delivery.path(astra, ref)
    finally:
        loop.store.close()


def test_terra_gets_references_without_automatic_board_expansion(tmp_path):
    loop, _, lead, _, task = setup(tmp_path)
    try:
        publish(loop, lead, task)
        request, _ = loop.context.request(loop.agents.terra(lead), [], task=task)
        assert "Relevant detail" not in json.dumps(request)
        assert not frames(loop, request)
    finally:
        loop.store.close()


async def test_semantic_answer_and_new_user_views_keep_the_same_current_revision(tmp_path):
    loop = Loop(tmp_path, Scripted(), memory_format="semantic")
    astra = Actor("astra")
    try:
        memory, repo = Memory(loop.store), Repository(loop.store, "astra")
        memory.publish(
            astra,
            "astra",
            repo.version()["revision"],
            [{"path": "L0.md", "text": "Identity A"}],
            operation="a",
        )
        await answered(loop)
        task = Tasks(loop.store).register(astra, [loop.package("question")], "question")
        original = loop.context.history(astra)
        memory.publish(
            astra,
            "astra",
            repo.version()["revision"],
            [{"path": "L0.md", "text": "Identity B"}],
            operation="b",
        )
        followup, _ = loop.context.request(astra, [late(loop)], task=task)
        normal, _ = loop.context.request(
            astra, [late(loop, ident="new-user", sender="user")], task=task
        )
        assert followup["input"][0] == normal["input"][0] == original[0]
        for request in (followup, normal):
            seen = loop.context.memories.seen(request["input"])
            assert loop.store.read(seen["astra/L0.md"]["source"]).decode() == "Identity B"
        assert loop.context.history(astra) == original
    finally:
        loop.store.close()


def test_reversion_and_deletion_replace_visible_state_without_rewriting_history(tmp_path):
    loop = Loop(tmp_path, Scripted(), memory_format="semantic")
    astra = Actor("astra")
    try:
        memory, repo = Memory(loop.store), Repository(loop.store, "astra")
        for index, value in enumerate(("A", "B", "A", None)):
            memory.publish(
                astra,
                "astra",
                repo.version()["revision"],
                [{"path": "L0.md", "text": value}],
                operation="edit-" + str(index),
            )
            request, _ = loop.context.request(astra, [])
            seen = loop.context.memories.seen(request["input"])["astra/L0.md"]
            assert (loop.store.read(seen["source"]).decode() if seen["source"] else None) == value
            retain(loop, astra, request, "exposed-" + str(index))
        repeated, _ = loop.context.request(astra, [])
        assert len(frames(loop, repeated)) == 4
        assert "file was deleted" in frames(loop, repeated)[-1]["content"]
    finally:
        loop.store.close()
