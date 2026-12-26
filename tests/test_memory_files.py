import subprocess

import pytest

from bloom41.agents import Actor, Agents
from bloom41.memory_files import MemoryFiles
from bloom41.messages import Messages
from bloom41.store import Store, digest


def setup(tmp_path):
    store = Store(tmp_path)
    Agents(store).bootstrap()
    Messages(store).deliver("user", "astra", "Deliver a tested feature", message_id="question")
    store.event(
        "turn.state",
        "definition",
        {"id": "definition", "scope": "astra", "status": "completed", "origin": "question"},
        key="definition",
    )
    return store, MemoryFiles(store)


def edit(memory, ident, arguments, *, turn="definition", actor=Actor("astra")):
    return memory.write(
        actor, {"id": ident, "name": "edit_file", "turn": turn, "arguments": arguments}, arguments
    )


def test_plain_task_revisions_keep_creation_checkpoint_and_mirror_only_on_writes(
    tmp_path, monkeypatch
):
    store, memory = setup(tmp_path)
    try:
        first = {
            "path": "memory/L1/question.md",
            "text": "# Feature\nDeliver the UI and tests.",
            "expected_sha256": None,
        }
        a = edit(memory, "first", first)
        assert a["task"]["task_id"] == "question"
        assert a["task"]["original_checkpoint"] == a["task"]["checkpoint_turn"] == "definition"
        assert len(a["git"]) == 40
        store.event(
            "turn.state",
            "updated",
            {"id": "updated", "scope": "astra", "status": "completed", "origin": "question"},
            key="updated",
        )
        b = edit(
            memory,
            "second",
            {
                "path": first["path"],
                "replacements": [{"old": "UI and tests", "new": "accessible UI and tests"}],
                "expected_sha256": a["sha256"],
            },
            turn="updated",
        )
        assert b["task"]["original_checkpoint"] == "definition"
        assert b["task"]["checkpoint_turn"] == "updated"
        assert b["task"]["revision"] != a["task"]["revision"]
        edit(memory, "first", first)
        path = Agents(store).path("astra") / first["path"]
        assert "accessible" in path.read_text()
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("Git on a read")),
        )
        files = memory.catalog("astra")
        assert any(f["relative"] == "L1/question.md" for f in files)
        assert store.task_rows("astra")[0]["revision"] == b["task"]["revision"]
    finally:
        store.close()


def test_entity_nested_lessons_and_exact_patch_conflicts(tmp_path):
    store, memory = setup(tmp_path)
    try:
        entity = edit(
            memory,
            "entity",
            {
                "path": "memory/entities/user.md",
                "text": "# User\nPrefers evidence.",
                "aliases": ["owner", "user"],
            },
        )
        edit(
            memory,
            "lesson",
            {
                "path": "memory/L2/lessons/testing.md",
                "text": "# Testing recoverable effects\nScope: runtime work\nKeep receipts.",
            },
        )
        assert store.entity_rows("astra")[0]["aliases"] == ["owner", "user"]
        assert "L2/lessons/testing.md" in {f["relative"] for f in memory.catalog("astra")}
        with pytest.raises(ValueError, match="revision changed"):
            edit(
                memory,
                "stale",
                {"path": "memory/entities/user.md", "text": "Wrong", "expected_sha256": "0" * 64},
            )
        with pytest.raises(ValueError, match="exact old string"):
            edit(
                memory,
                "bad-patch",
                {
                    "path": "memory/entities/user.md",
                    "replacements": [{"old": "missing", "new": "other"}],
                },
            )
        assert (
            digest((Agents(store).path("astra") / "memory/entities/user.md").read_bytes())
            == entity["sha256"]
        )
    finally:
        store.close()


def test_memory_recovery_restores_accepted_bytes_without_replaying_an_edit(tmp_path):
    store, memory = setup(tmp_path)
    try:
        args = {
            "path": "memory/L3/project/episode.md",
            "text": "# Episode\nUnresolved deployment check.",
        }
        result = edit(memory, "episode", args)
        path = Agents(store).path("astra") / args["path"]
        path.unlink()
        memory.recover("astra")
        assert path.read_text() == args["text"]
        assert len(store.events("memory.accepted")) == 1
        assert result["checkpoint_turn"] == "definition"
    finally:
        store.close()


def test_task_completion_requires_a_review_and_helpers_cannot_publish(tmp_path):
    store, memory = setup(tmp_path)
    try:
        a = edit(memory, "first", {"path": "memory/L1/question.md", "text": "Deliver UI and tests"})
        with pytest.raises(ValueError, match="review_task"):
            edit(
                memory,
                "done",
                {
                    "path": "memory/L1/question.md",
                    "text": "Done",
                    "expected_sha256": a["sha256"],
                    "task_status": "completed",
                },
            )
        branch = Agents(store).fork(Actor("astra"), "branch-one", {}, "Review")
        with pytest.raises(PermissionError, match="persistent owner"):
            edit(memory, "helper", {"path": "memory/L0.md", "text": "Changed"}, actor=branch)
        with pytest.raises((PermissionError, ValueError)):
            edit(memory, "escape", {"path": "memory/L2/../../other.md", "text": "Bad"})
        assert store.task_rows("astra")[0]["status"] == "active"
    finally:
        store.close()
