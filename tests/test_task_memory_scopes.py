import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.cli import main
from bloom41.loop import Loop
from bloom41.memory import Memory
from bloom41.tasks import Tasks
from test_models_context import Scripted, reply


def assign(loop, sender, actor, ident, origin=None):
    loop.messages.deliver(
        sender,
        actor.scope,
        "Instruction " + ident,
        message_id=ident,
        metadata={"origin": origin} if origin else {},
    )
    packet = loop.package(ident)
    task = Tasks(loop.store).register(actor, [packet], origin or ident)
    return packet, task


def team(loop):
    astra, lead, peer = Actor("astra"), Actor("lead"), Actor("peer")
    for actor in (lead, peer):
        loop.agents.create(actor.agent, "sol", "Investigate " + actor.agent, principal=astra)
    _, task = assign(loop, "user", astra, "question")
    assign(loop, "astra", lead, "lead-assignment", "question")
    assign(loop, "astra", peer, "peer-assignment", "question")
    return astra, lead, peer, task


async def test_mixed_tasks_retain_separate_roots_and_refinement_membership(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("")))
    loop.models.grant(1)
    astra = Actor("astra")
    try:
        _, old = assign(loop, "user", astra, "old-question")
        late, _ = assign(loop, "specialist", astra, "old-report", "old-question")
        loop.messages.deliver("user", "astra", "New question", message_id="new-question")
        new = loop.package("new-question")
        await loop.advance(astra, [late, new])
        turn = loop.turns(astra)[-1]
        tasks = Tasks(loop.store)
        assert turn["origin"] == "new-question"
        assert turn["task"] != old
        assert tasks.get(turn["task"])["origin"] == "new-question"
        _, refinement = assign(loop, "user", astra, "clarify-old", "old-question")
        assert refinement == old
        assert tasks.member(astra, old) and tasks.member(astra, turn["task"])
        assert len(loop.store.events("task.created")) == 2
    finally:
        loop.store.close()


def test_l1_is_collaborative_for_same_task_but_private_layers_remain_owned(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        memory = Memory(loop.store)
        path = f"L1/{task}/claims/funding.md"
        for actor in (astra, lead, peer):
            memory.authorize(actor, "lead", path, write=True)
        loop.agents.create("other", "sol", "Unrelated", principal=astra)
        with pytest.raises(PermissionError):
            memory.authorize(Actor("other"), "lead", path)
        for actor in (astra, peer):
            for private in ("L0.md", "L2/lessons/example.md", "L3/project/history.md"):
                with pytest.raises(PermissionError):
                    memory.authorize(actor, "lead", private, write=True)
                with pytest.raises(PermissionError):
                    memory.authorize(actor, "lead", private)
        for layer in ("L0.md", "L2/lessons/example.md", "L3/project/history.md"):
            memory.authorize(lead, "lead", layer, write=True)
    finally:
        loop.store.close()


def test_fork_membership_comes_from_its_seed_not_future_parent_tasks(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        request, tools = loop.context.request(lead, [])
        loop.save_turn(
            {"id": "seed-turn", "scope": "lead", "origin": "question", "status": "completed"}
        )
        branch = loop.agents.fork(
            lead,
            "branch-scope",
            {"request": loop.store.put(request), "tools": tools, "turn": "seed-turn"},
            "Check one claim",
        )
        _, later = assign(loop, "user", astra, "later-question")
        assign(loop, "astra", lead, "later-lead", "later-question")
        assign(loop, "astra", peer, "later-peer", "later-question")
        tasks, memory = Tasks(loop.store), Memory(loop.store)
        assert tasks.member(branch, task) and not tasks.member(branch, later)
        memory.authorize(branch, "peer", f"L1/{task}/tasks/check.md", write=True)
        memory.authorize(branch, "lead", f"L1/{task}/claims/check.md", write=True)
        with pytest.raises(PermissionError):
            memory.authorize(branch, "lead", f"L1/{later}/tasks/check.md", write=True)
        for path in ("L0.md", "L2/lesson.md", "L3/episode.md"):
            memory.authorize(branch, "lead", path)
            with pytest.raises(PermissionError):
                memory.authorize(branch, "lead", path, write=True)
    finally:
        loop.store.close()


def test_peer_report_does_not_assign_its_recipient_to_an_unrelated_task(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        _, other = assign(loop, "user", astra, "separate-question")
        assign(loop, "astra", peer, "separate-assignment", "separate-question")
        assign(loop, "peer", lead, "peer-report", "separate-question")
        assert Tasks(loop.store).member(lead, task)
        assert not Tasks(loop.store).member(lead, other)
        with pytest.raises(PermissionError):
            Memory(loop.store).authorize(lead, "peer", f"L1/{other}/claims/check.md")
    finally:
        loop.store.close()


def test_explicit_owner_read_sharing_revocation_and_terra_read_only(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        memory = Memory(loop.store)
        path = "L2/lessons/method.md"
        memory.grant(lead, "lead", path, "peer", enabled=True, operation="share")
        memory.authorize(peer, "lead", path)
        with pytest.raises(PermissionError):
            memory.authorize(peer, "lead", path, write=True)
        with pytest.raises(PermissionError):
            memory.grant(astra, "lead", path, "peer", enabled=True, operation="proxy")
        with pytest.raises(ValueError):
            memory.grant(lead, "lead", "L0.md", "peer", enabled=True, operation="private")
        memory.grant(lead, "lead", path, "peer", enabled=False, operation="revoke")
        with pytest.raises(PermissionError):
            memory.authorize(peer, "lead", path)
        terra = loop.agents.terra(lead)
        memory.authorize(terra, "lead", f"L1/{task}/tasks/current.md")
        with pytest.raises(PermissionError):
            memory.authorize(terra, "lead", f"L1/{task}/tasks/current.md", write=True)
    finally:
        loop.store.close()


def test_task_cli_refines_recorded_origin_without_inference(tmp_path, monkeypatch, capsys):
    loop = Loop(tmp_path, Scripted())
    _, task = assign(loop, "user", Actor("astra"), "original")
    before = Tasks(loop.store).listing()
    loop.store.close()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bloom41",
            "--root",
            str(tmp_path),
            "post",
            "More detail",
            "--task",
            task,
            "--id",
            "refinement",
        ],
    )
    main()
    posted = json.loads(capsys.readouterr().out)
    assert posted["id"] == "refinement"
    monkeypatch.setattr(sys, "argv", ["bloom41", "--root", str(tmp_path), "tasks"])
    main()
    assert json.loads(capsys.readouterr().out) == before
    reopened = Loop(tmp_path, Scripted())
    try:
        assert reopened.package("refinement")["metadata"]["origin"] == "original"
        assert Tasks(reopened.store).get(task)["origin"] == "original"
        assert not reopened.store.events("model.started")
    finally:
        reopened.store.close()
