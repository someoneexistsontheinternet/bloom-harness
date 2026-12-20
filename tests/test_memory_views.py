import json

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.store import digest
from test_answer_context import answered, late
from test_models_context import Scripted, reply


def publish(loop, actor, text, ident, *, shared=False):
    path = "shared/memory/L1.md" if shared else "memory/L1.md"
    root = loop.store.root / "workspace/shared" if shared else loop.agents.path(actor)
    expected = digest((root / "memory/L1.md").read_bytes())
    args = {"path": path, "text": text, "expected_sha256": expected}
    return loop.context.publish_memory(
        actor, {"id": ident, "name": "edit_file", "turn": ident, "arguments": args}, args
    )


def updates(request):
    return [
        item["content"]
        for item in request["input"]
        if item.get("role") == "developer"
        and isinstance(item.get("content"), str)
        and item["content"].startswith("Accepted memory update:")
    ]


def retain(loop, actor, request, key):
    view = loop.context.request_view(loop.store.put(request))
    loop.context.append(actor, request["input"][view["input_start"] :], key=key)


async def test_answer_and_new_user_keep_frozen_base_with_same_appended_revision(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        publish(loop, actor, "Revision A", "a")
        await answered(loop)
        original = loop.context.history(actor)
        publish(loop, actor, "Revision B", "b")
        continuation, _ = loop.context.request(actor, [late(loop)])
        normal, _ = loop.context.request(actor, [late(loop, ident="user", sender="user")])
        assert continuation["input"][0] == normal["input"][0] == original[0]
        assert "Revision A" in original[0]["content"]
        assert (
            updates(continuation)
            == updates(normal)
            == ["Accepted memory update: private/L1.md\nRevision B"]
        )
        assert loop.context.history(actor) == original
        retain(loop, actor, continuation, "continuation-history")
        later, _ = loop.context.request(actor, [late(loop, ident="another", sender="user")])
        assert updates(later) == updates(continuation)
        assert loop.store.json(loop.store.put(continuation)) == continuation
    finally:
        loop.store.close()


def test_pending_projection_is_not_exposure_and_reverts_remain_visible(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        initial, _ = loop.context.request(actor, [])
        assert not updates(initial)
        publish(loop, actor, "Current agreement", "b")
        first, _ = loop.context.request(actor, [])
        repeated, _ = loop.context.request(actor, [])
        assert first == repeated and not updates({"input": loop.context.history(actor)})
        retain(loop, actor, first, "first-exposure")
        publish(loop, actor, "", "revert")
        reverted, _ = loop.context.request(actor, [])
        assert updates(reverted) == [
            "Accepted memory update: private/L1.md\nCurrent agreement",
            "Accepted memory update: private/L1.md\n",
        ]
        assert reverted["input"][: len(first["input"])] == first["input"]
    finally:
        loop.store.close()


def test_fork_keeps_seed_and_receives_later_owner_changes_without_republication(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        publish(loop, actor, "Frozen A", "a")
        parent, tools = loop.context.request(actor, [])
        fork = loop.agents.fork(
            actor,
            "branch-memory",
            {"request": loop.store.put(parent), "tools": tools},
            "Check the evidence",
        )
        publish(loop, actor, "Later B", "b")
        child, _ = loop.context.request(fork, [])
        assert child["input"][: len(parent["input"])] == parent["input"]
        assert child["instructions"] == parent["instructions"]
        assert updates(child) == ["Accepted memory update: private/L1.md\nLater B"]
        assert len(loop.store.events("memory.accepted")) == 2
    finally:
        loop.store.close()


def test_memory_view_survives_restart_and_excludes_other_owner_private_files(tmp_path):
    actor = Actor("astra")
    loop = Loop(tmp_path, Scripted())
    loop.agents.create("sol-other", "sol", "Other scope", principal=actor)
    loop.context.snapshot(actor)
    publish(loop, Actor("sol-other"), "Other private instruction", "other")
    publish(loop, actor, "Shared contribution", "shared", shared=True)
    before, _ = loop.context.request(actor, [])
    loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    try:
        after, _ = reopened.context.request(actor, [])
        assert before == after
        assert "Other private instruction" not in json.dumps(after)
        assert updates(after) == ["Accepted memory update: shared/L1.md\nShared contribution"]
    finally:
        reopened.store.close()


@pytest.mark.parametrize("branch", [False, True])
async def test_compaction_sees_current_memory_and_keeps_it_after_rebuild(tmp_path, branch):
    loop = Loop(tmp_path, Scripted(reply("Preserve the current commitments.")))
    owner = Actor("astra")
    loop.models.grant(1)
    try:
        publish(loop, owner, "Frozen A", "a")
        request, tools = loop.context.request(owner, [])
        actor = (
            loop.agents.fork(
                owner,
                "branch-compact",
                {"request": loop.store.put(request), "tools": tools},
                "Check",
            )
            if branch
            else owner
        )
        loop.context.snapshot(actor)
        publish(loop, owner, "Current B", "b")
        assert await loop.context.compact(actor, loop.models, force=True)
        assert "Current B" in json.dumps(loop.models.provider.requests[0])
        rebuilt, _ = loop.context.request(actor, [])
        assert json.dumps(rebuilt["input"]).count("Current B") == 1
        assert len(loop.store.events("memory.accepted")) == 2
    finally:
        loop.store.close()
