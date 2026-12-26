import json

import pytest

from bloom41.agents import Actor
from bloom41.checkpoints import Checkpoints
from bloom41.loop import Loop
from bloom41.memory_files import MemoryFiles
from bloom41.store import digest
from test_loop import call, final
from test_models_context import Scripted
from test_turn_provenance import dispatch


async def decision(loop, actor, ident, body, response, *, origin=None):
    loop.models.provider.result = response
    loop.models.grant(1)
    loop.messages.deliver(
        "user", actor.scope, body, message_id=ident, metadata={"origin": origin} if origin else {}
    )
    await loop.advance(actor, [loop.package(ident)])
    return loop.turns(actor)[-1]


async def test_checkpoint_keeps_native_tail_pairs_and_explicit_new_instructions(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        old = await decision(
            loop,
            actor,
            "question",
            "The task requires A and B",
            {
                "status": "completed",
                "output": [
                    call("read_file", {"path": "work/evidence.txt"}, "read"),
                    final("I will check both requirements."),
                ],
            },
        )
        args = {
            "path": "memory/L0.md",
            "text": "A new private note after the checkpoint",
            "expected_sha256": digest((loop.agents.path(actor) / "memory/L0.md").read_bytes()),
        }
        MemoryFiles(loop.store).write(
            actor, {"id": "edit", "name": "edit_file", "turn": old["id"], "arguments": args}, args
        )
        current = await decision(
            loop,
            actor,
            "update",
            "B now means accessibility, not color",
            {"status": "completed", "output": []},
            origin="question",
        )
        result = await loop.fork_api(
            actor,
            {"id": "fork", "turn": current["id"]},
            {
                "question": "Review completion",
                "checkpoint_turn": old["id"],
                "include_response": True,
                "terra": False,
            },
        )
        branch = Actor("astra", result["branch"])
        seed = loop.store.latest("branch.created", branch.scope)["data"]["seed"]
        before = loop.store.json(old["request"])
        tail = Checkpoints(loop.store).tail(seed)
        request, _ = loop.context.request(branch, loop.ready(branch))
        assert request["instructions"] == before["instructions"]
        assert request["tools"] == before["tools"]
        assert request["input"][: len(before["input"])] == before["input"]
        assert request["input"][len(before["input"]) : len(before["input"]) + len(tail)] == tail
        serialized = json.dumps(request)
        assert "B now means accessibility" in serialized
        assert "A new private note" not in serialized
        assert not loop.store.latest("agent.created", loop.agents.terra(branch).scope)
        loop.inbox.prepare(branch)
        assert not loop.store.events("inbox.requested", branch.scope)
        repeat = await loop.fork_api(
            actor,
            {"id": "fork", "turn": current["id"]},
            {
                "question": "Review completion",
                "checkpoint_turn": old["id"],
                "include_response": True,
                "terra": False,
            },
        )
        assert repeat == result
    finally:
        loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    try:
        assert not reopened.store.latest("agent.created", reopened.agents.terra(branch).scope)
        assert reopened.ready(branch)
    finally:
        reopened.store.close()


async def test_input_only_checkpoint_and_single_level_leaf_audits(tmp_path):
    loop = Loop(tmp_path, Scripted())
    owner = Actor("astra")
    try:
        turn = await decision(
            loop,
            owner,
            "question",
            "Check A",
            {"status": "completed", "output": [final("Expect A")]},
        )
        first = await loop.fork_api(
            owner,
            {"id": "forward", "turn": turn["id"]},
            {"question": "Work", "include_response": False, "terra": False},
        )
        leaf = Actor("astra", first["branch"])
        child_turn = dispatch(
            loop,
            leaf,
            "leaf-decision",
            [],
            required=False,
            inputs=[loop.messages.pending(leaf)[0]["id"]],
        )
        with pytest.raises(PermissionError):
            await loop.fork_api(
                leaf, {"id": "forward-again", "turn": child_turn["id"]}, {"question": "New work"}
            )
        audit = await loop.fork_api(
            leaf,
            {"id": "audit", "turn": child_turn["id"]},
            {
                "question": "Review earlier expectation",
                "checkpoint_turn": turn["id"],
                "include_response": True,
                "terra": False,
            },
        )
        second = Actor("astra", audit["branch"])
        assert not loop.agents.can_audit(second)
        assert "fork_self" not in {d["name"] for d in loop.context.tools(second)}
        with pytest.raises(PermissionError):
            loop.jobs.submit(
                second, "fork_self", {"question": "Again", "checkpoint_turn": turn["id"]}
            )
    finally:
        loop.store.close()


async def test_explicit_retirement_reactivation_and_authority(tmp_path):
    loop = Loop(tmp_path, Scripted())
    owner = Actor("astra")
    try:
        turn = await decision(
            loop, owner, "question", "Check", {"status": "completed", "output": []}
        )
        result = await loop.fork_api(
            owner,
            {"id": "fork", "turn": turn["id"]},
            {"question": "Review", "include_response": True, "terra": False},
        )
        actor = Actor("astra", result["branch"])
        inputs = [p["id"] for p in loop.messages.pending(actor)]
        dispatch(loop, actor, "done", [], required=False, inputs=inputs)
        assert actor in loop.scopes()  # A completed/empty model turn is not retirement.
        await loop.finish_branch_api(
            actor, {"id": "finish", "turn": "done"}, {"reason": "Review complete"}
        )
        loop.retire_ready()
        assert actor not in loop.scopes()
        assert loop.store.branch_tree("astra")["branches"][0]["status"] == "retired"
        loop.messages.deliver(
            "astra",
            actor.scope,
            "One follow-up",
            message_id="followup",
            metadata={"origin": "question"},
        )
        assert actor in loop.scopes() and loop.ready(actor)
        loop.retire_ready()
        assert actor in loop.scopes()
        with pytest.raises(PermissionError):
            await loop.finish_branch_api(owner, {"id": "bad"}, {})
        loop.agents.create("other", "sol", "Other task", principal=owner)
        with pytest.raises(PermissionError):
            Checkpoints(loop.store).turn(Actor("other"), turn["id"], include_response=True)
    finally:
        loop.store.close()
