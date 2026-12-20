import subprocess

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory import INITIAL, Memory, Repository
from bloom41.store import Store
from test_models_context import Scripted


def test_private_git_tracks_only_semantic_notes_and_searches_nested_text(tmp_path):
    store = Store(tmp_path)
    repo = Repository(store, "sol-project")
    try:
        store.put(b"raw-model-payload", "application/json")
        files = {
            **INITIAL,
            "L2/lessons/conditions.md": "# Scope\nCheck the original conditions.\n",
            "L3/project/episode.md": "# Investigation\nEvidence remains in DRAM.\n",
        }
        row = repo.initialize(files)
        assert set(repo.paths()) == set(files)
        assert repo.read("L2/lessons/conditions.md")["text"] == files["L2/lessons/conditions.md"]
        assert repo.search("conditions", prefix="L2/") == [
            {
                "path": "L2/lessons/conditions.md",
                "revision": "m" + str(row["seq"]),
                "line": 2,
                "text": "Check the original conditions.",
            }
        ]
        assert repo.git_dir.is_relative_to(store.control)
        assert not list((store.root / "workspace").rglob(".git"))
        assert repo.git("rev-list", "--count", repo.ref).strip() == b"1"
        assert repo.git("config", "--get", "remote.origin.url", check=False).returncode != 0
        repeated = repo.initialize(files)
        assert (repeated["key"], repeated["data"]) == (row["key"], row["data"])
        assert len(store.events("memory.initialized")) == 1
    finally:
        store.close()


def test_initial_commit_recovery_reuses_exact_version_after_acknowledgment_failure(
    tmp_path, monkeypatch
):
    store = Store(tmp_path)
    repo = Repository(store, "sol-project")
    event = store.event

    def stop(kind, *args, **kwargs):
        if kind == "memory.initialized":
            raise RuntimeError("Interrupted after Git reference publication")
        return event(kind, *args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(store, "event", stop)
            with pytest.raises(RuntimeError, match="Interrupted"):
                repo.initialize()
        original = repo.head()
        assert original and not repo.versions()
        with pytest.raises(ValueError, match="Unknown memory revision"):
            repo.read("L0.md")
        row = repo.initialize()
        assert row["data"]["commit"] == original
        assert repo.git("rev-list", "--count", repo.ref).strip() == b"1"
        assert len(store.events("memory.initializing")) == 1
    finally:
        store.close()


def test_historical_reads_use_published_revisions_and_reject_other_scope_ids(tmp_path):
    store = Store(tmp_path)
    one, two = Repository(store, "sol-one"), Repository(store, "sol-two")
    try:
        first = one.initialize({**INITIAL, "L0.md": "Owner one"})
        other = two.initialize({**INITIAL, "L0.md": "Owner two"})
        child = one.build(
            first["data"]["commit"],
            {"L0.md": "Unacknowledged update"},
            editor="sol-one",
            stamp=first["at"],
            operation="fixture",
        )
        one.git("update-ref", one.ref, child, first["data"]["commit"])
        assert one.read("L0.md")["text"] == "Owner one"
        assert one.read("L0.md", "m" + str(first["seq"]))["text"] == "Owner one"
        for revision in ("m" + str(other["seq"]), other["data"]["commit"], child, "HEAD"):
            with pytest.raises(ValueError, match="Unknown memory revision"):
                one.read("L0.md", revision)
    finally:
        store.close()


@pytest.mark.parametrize(
    "path",
    [
        "../L0.md",
        "/L0.md",
        "L3/../L0.md",
        "L1/.git/config.md",
        "DRAM/result.md",
        "L3/capture.png",
        "L2//lesson.md",
    ],
)
def test_memory_store_rejects_nonsemantic_or_escaping_paths_before_writing(tmp_path, path):
    store = Store(tmp_path)
    repo = Repository(store, "owner")
    try:
        with pytest.raises(ValueError):
            repo.initialize({path: "Not accepted"})
        assert not repo.git_dir.exists()
        assert not store.events("memory.initializing")
    finally:
        store.close()


def test_memory_git_ignores_inherited_git_worktree_configuration(tmp_path, monkeypatch):
    store = Store(tmp_path / "workspace")
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    subprocess.run(["git", "init", "--quiet", str(unrelated)], check=True)
    monkeypatch.setenv("GIT_DIR", str(unrelated / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(unrelated))
    try:
        repo = Repository(store, "owner")
        repo.initialize()
        assert repo.paths() == sorted(INITIAL)
        assert not (unrelated / ".git/refs/heads/memory").exists()
        assert not (unrelated / "L0.md").exists()
    finally:
        store.close()


def test_existing_memory_reader_keeps_legacy_layout_without_automatic_migration(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        path = loop.agents.path(actor) / "memory/L2/old-episode.md"
        path.write_text("Original historical classification")
        result = Memory(loop.store).legacy(actor)
        assert result == loop.context.memory(actor)
        assert result["private"]["L2_index"][0]["path"] == "memory/L2/old-episode.md"
        assert not loop.store.events("memory.initialized")
        assert not (loop.store.control / "memory").exists()
    finally:
        loop.store.close()
