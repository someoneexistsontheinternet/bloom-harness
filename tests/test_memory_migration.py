import fcntl
import json
from pathlib import Path
import sys

import pytest

from bloom41.agents import Actor, resource_directory
from bloom41.cli import main
from bloom41.loop import Loop
from bloom41.memory import INITIAL, Memory, Repository, configure
from bloom41.memory_guidance import LEGACY, SEMANTIC
from bloom41.memory_migration import MemoryMigration, inspect
from bloom41.store import Store
from test_memory_views import retain
from test_models_context import Scripted, reply


def legacy(path):
    loop = Loop(path, Scripted())
    root = loop.agents.path("astra")
    (root / "memory/L0.md").write_text("Persistent identity")
    (root / "memory/L1.md").write_text("Keep the unfinished parent question owned.")
    (root / "memory/L2/history.md").write_text("Original history; not a universal lesson.")
    (root / "memory/L2/recent.md").write_text("An original file using a future default name.")
    return loop, root


def test_copy_first_migration_retains_old_bytes_aliases_and_exact_native_prefix(tmp_path):
    loop, root = legacy(tmp_path)
    actor = Actor("astra")
    before = {
        p.relative_to(root / "memory").as_posix(): p.read_bytes()
        for p in (root / "memory").rglob("*.md")
    }
    request, _ = loop.context.request(actor, [])
    retain(loop, actor, request, "before-migration")
    original = loop.context.history(actor)
    try:
        migration = MemoryMigration(loop.store)
        prepared = migration.prepare()
        assert configure(loop.store) == "legacy" and not loop.store.events("memory.initialized")
        manifest = json.loads(Path(prepared["manifest"]).read_text())
        for name, raw in before.items():
            assert (
                Path(prepared["manifest"]).parent / "originals/astra" / name
            ).read_bytes() == raw
        result = migration.activate(prepared["id"])
        assert result["format"] == configure(loop.store) == "semantic"
        assert loop.context.history(actor) == original
        for name, raw in before.items():
            assert (root / "memory" / name).read_bytes() == raw
        repo = Repository(loop.store, "astra")
        assert repo.read("L1/legacy.md")["text"] == before["L1.md"].decode()
        assert repo.read("L3/legacy/L2/history.md")["text"] == before["L2/history.md"].decode()
        assert "L2/history.md" not in repo.paths() and "L2/recent.md" not in repo.paths()
        memory = Memory(loop.store)
        assert (
            memory.read(actor, "astra", "L2/history.md")["text"] == before["L2/history.md"].decode()
        )
        alias = loop.context.memories.read_result(actor, "astra", "L2/history.md")
        assert alias["path"] == "L3/legacy/L2/history.md"
        fresh, _ = loop.context.request(actor, [])
        assert "unfinished parent question" in json.dumps(fresh)
        assert "supersedes older memory-edit instructions" in json.dumps(fresh)
        assert fresh["input"][0] == request["input"][0]
        assert SEMANTIC in (root / "instructions.md").read_text()
        assert LEGACY["astra"] not in (root / "instructions.md").read_text()
        assert migration.activate(prepared["id"]) == result
        assert all(
            item["classification"] == "unclassified legacy history"
            for item in manifest["owners"]["astra"]["mapping"]
            if item["original"].startswith("L2/")
        )
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()
    resumed = Loop(tmp_path, Scripted())
    try:
        assert configure(resumed.store) == "semantic"
        assert (
            Memory(resumed.store)
            .read(actor, "astra", "L1.md")["text"]
            .startswith("Keep the unfinished")
        )
        assert (root / "tools/memory.py").exists() and (root / "tools/memory_recall.py").exists()
    finally:
        resumed.store.close()


@pytest.mark.parametrize("boundary", ["memory.initialized", "memory.migration_activated"])
def test_migration_activation_recovers_without_duplicate_commit_or_lost_originals(
    tmp_path, monkeypatch, boundary
):
    loop, root = legacy(tmp_path)
    migration = MemoryMigration(loop.store)
    prepared = migration.prepare()
    original = loop.store.event
    try:

        def interrupt(kind, *args, **kwargs):
            if kind == boundary:
                raise OSError("Interrupted activation fixture")
            return original(kind, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(loop.store, "event", interrupt)
            with pytest.raises(OSError):
                migration.activate(prepared["id"])
        with pytest.raises(ValueError, match="Finish the recorded"):
            configure(loop.store)
        assert inspect(loop.store)["pending_migration"] == prepared["id"]
        result = migration.activate(prepared["id"])
        assert result["format"] == "semantic"
        for owner in ("astra", "shared"):
            repo = Repository(loop.store, owner)
            assert repo.git("rev-list", "--count", repo.ref).strip() == b"1"
        assert (
            root / "memory/L2/history.md"
        ).read_text() == "Original history; not a universal lesson."
    finally:
        loop.store.close()


def test_migration_rejects_changed_files_active_runner_and_unsettled_work(tmp_path):
    loop, root = legacy(tmp_path)
    try:
        migration = MemoryMigration(loop.store)
        with (loop.store.control / "runtime.lock").open("a+") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with pytest.raises(RuntimeError, match="runner"):
                migration.prepare()
        prepared = migration.prepare()
        (root / "memory/L1.md").write_text("A newer commitment")
        with pytest.raises(ValueError, match="changed after preparation"):
            migration.activate(prepared["id"])
        assert not loop.store.events("memory.migration_activating")
        loop.save_turn({"id": "pending", "status": "prepared", "scope": "astra"})
        with pytest.raises(RuntimeError, match="pending or uncertain"):
            migration.prepare()
    finally:
        loop.store.close()


def test_semantic_initializer_keeps_custom_seed_and_rejects_untracked_nonempty_memory(
    tmp_path, monkeypatch
):
    store = Store(tmp_path / "seed")
    try:
        repo = Repository(store, "astra")
        first = repo.initialize({**INITIAL, "L0.md": "Custom seed"})
        monkeypatch.setitem(INITIAL, "L0.md", "A later code default")
        assert repo.initialize()["data"] == first["data"]
        assert repo.read("L0.md")["text"] == "Custom seed"
    finally:
        store.close()
    path = tmp_path / "untracked/workspace/agents/astra/memory/L0.md"
    path.parent.mkdir(parents=True)
    path.write_text("Existing nonempty memory without a journal")
    with pytest.raises(ValueError, match="nonempty"):
        Loop(tmp_path / "untracked", Scripted(), memory_format="semantic")
    assert path.read_text() == "Existing nonempty memory without a journal"


@pytest.mark.parametrize("change", ["new-note", "custom-tool"])
def test_migration_preflight_preserves_new_notes_and_custom_tools(tmp_path, change):
    loop, root = legacy(tmp_path)
    try:
        migration = MemoryMigration(loop.store)
        prepared = migration.prepare()
        path = root / ("memory/L2/new.md" if change == "new-note" else "tools/memory.py")
        path.write_text("Operator's later contribution")
        with pytest.raises(ValueError, match="gained files|custom memory tool"):
            migration.activate(prepared["id"])
        assert path.read_text() == "Operator's later contribution"
        assert not loop.store.events("memory.migration_activating")
    finally:
        loop.store.close()


def test_cli_defaults_fresh_init_to_semantic_and_preserves_existing_legacy(
    tmp_path, monkeypatch, capsys
):
    def cli(*args):
        monkeypatch.setattr(sys, "argv", ["bloom41", "--root", str(tmp_path / "fresh"), *args])
        main()
        return json.loads(capsys.readouterr().out)

    assert cli("init")["model_calls"] == 0
    value = cli("memory", "status")
    assert value["format"] == "semantic" and len(value["owners"]) == 2
    assert value["completed_input_views"] == []
    loop = Loop(tmp_path / "legacy", Scripted())
    loop.store.close()
    monkeypatch.setattr(sys, "argv", ["bloom41", "--root", str(tmp_path / "legacy"), "init"])
    main()
    capsys.readouterr()
    store = Store(tmp_path / "legacy")
    try:
        assert configure(store) == "legacy"
    finally:
        store.close()


async def test_semantic_contracts_and_inspector_distinguish_prepared_from_used_views(tmp_path):
    loop = Loop(tmp_path, Scripted(reply("")), memory_format="semantic")
    actor = Actor("astra")
    try:
        profile = (loop.agents.path(actor) / "instructions.md").read_text()
        assert SEMANTIC in profile and LEGACY["astra"] not in profile
        memory, repo = Memory(loop.store), Repository(loop.store, "astra")
        memory.publish(
            actor,
            "astra",
            repo.version()["revision"],
            [{"path": "L0.md", "text": "Retain this identity."}],
            operation="identity",
        )
        loop.context.request(actor, [])
        assert inspect(loop.store)["completed_input_views"] == []
        loop.models.grant(1)
        loop.messages.deliver("user", "astra", "A simple question", message_id="question")
        await loop.advance(actor, [loop.package("question")])
        report = inspect(loop.store)
        assert len(report["completed_input_views"]) == 1
        assert report["publications"][0]["editor"] == "astra"
        terra = loop.agents.terra(actor)
        assert not (loop.agents.path(terra) / "memory/L0.md").exists()
        assert loop.delivery.path(terra, "memory/L0.md").read_text() == "Retain this identity."
        assert (
            (resource_directory("profiles") / "astra.md")
            .read_text()
            .endswith(LEGACY["astra"] + "\n")
        )
    finally:
        loop.store.close()
