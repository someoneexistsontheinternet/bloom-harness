import json
import subprocess
import sys

import pytest

from bloom41.agents import Actor, resource_directory
from bloom41.loop import Loop
from bloom41.names import Names
from bloom41.store import digest
from bloom41.tool_sync import known_versions, pending, sync_tools
from test_models_context import Scripted


OLD_READ = b'INTERACTIVE = True\nasync def run(tool, path: str):\n    """Read a file."""\n    return {"text": tool.path(path).read_text()}\n'


def legacy(loop, monkeypatch):
    root = loop.agents.path("astra")
    (root / "tools/read_file.py").write_bytes(OLD_READ)
    (root / "tools/trace_tree.py").unlink()
    old = b"An earlier bundled role contract."
    (root / "instructions.md").write_bytes(old)
    known = known_versions()
    known.setdefault("tools/bundled/read_file.py", []).append(digest(OLD_READ))
    known.setdefault("profiles/astra.md", []).append(digest(old))
    monkeypatch.setattr("bloom41.tool_sync.known_versions", lambda: known)
    return root


def test_sync_adds_updates_and_preserves_customizations_with_exact_contract_boundary(
    tmp_path, monkeypatch
):
    loop = Loop(tmp_path, Scripted())
    root = legacy(loop, monkeypatch)
    actor = Actor("astra")
    custom = (root / "tools/search.py").read_text() + "\n# Agent-maintained change\n"
    (root / "tools/search.py").write_text(custom)
    snapshot = loop.context.snapshot(actor)
    loop.context.append(
        actor,
        [{"role": "user", "content": "Retain my original instruction verbatim."}],
        key="original",
    )
    request, _ = loop.context.request(actor, [])
    try:
        preview = sync_tools(loop.store, "astra", update_instructions=True, dry_run=True)
        assert not loop.store.events("tools.sync_started")
        assert not (root / "tools/trace_tree.py").exists()
        assert len(preview["changes"]) == 3
        result = sync_tools(loop.store, "astra", update_instructions=True)
        assert {r["path"] for r in result["files"] if r["status"] == "updated"} == {
            "tools/read_file.py",
            "tools/trace_tree.py",
            "instructions.md",
        }
        assert (root / "tools/search.py").read_text() == custom
        assert result["preserved"][0]["path"] == "tools/search.py"
        new = loop.context.snapshot(actor)
        assert new["data"]["replaced_snapshot"] == snapshot["key"]
        assert new["data"]["instructions"] == Names(loop.store).render(
            (resource_directory("profiles") / "astra.md").read_text()
        )
        assert (
            json.dumps(loop.context.history(actor)).count(
                "Retain my original instruction verbatim."
            )
            == 1
        )
        updated, _ = loop.context.request(actor, [])
        assert updated["instructions"] == request["instructions"]
        assert updated["tools"] == request["tools"]
        assert updated["input"][: len(request["input"])] == request["input"]
        notices = updated["input"][len(request["input"]) :]
        assert any(
            Names(loop.store).render((resource_directory("profiles") / "astra.md").read_text())
            in item.get("content", "")
            for item in notices
        )
        assert any("Current action capabilities" in item.get("content", "") for item in notices)
        loop.context.append(actor, notices, key="accepted-updates")
        again, _ = loop.context.request(actor, [])
        assert again["input"] == updated["input"]  # Reading again does not duplicate notices.
        assert request["instructions"].startswith("An earlier bundled role contract.")
        assert sync_tools(loop.store, "astra", update_instructions=True)["files"] == []
        assert not pending(loop.store)
    finally:
        loop.store.close()


async def test_sync_cannot_overlap_runner_and_interrupted_publication_resumes_without_inference(
    tmp_path, monkeypatch
):
    loop = Loop(tmp_path, Scripted())
    root = legacy(loop, monkeypatch)
    loop.context.snapshot(Actor("astra"))
    await loop.jobs.start()
    with pytest.raises(RuntimeError, match="Stop the workspace runner"):
        sync_tools(loop.store, "astra", update_instructions=True)
    await loop.jobs.close()
    event = loop.store.event

    def stop(kind, *args, **kwargs):
        if kind == "tools.sync_file":
            raise RuntimeError("Stopped after a file write")
        return event(kind, *args, **kwargs)

    monkeypatch.setattr(loop.store, "event", stop)
    with pytest.raises(RuntimeError, match="Stopped after"):
        sync_tools(loop.store, "astra", update_instructions=True)
    assert pending(loop.store)
    with pytest.raises(RuntimeError, match="interrupted tools sync"):
        await loop.jobs.start()
    assert loop.jobs.lock is None
    monkeypatch.setattr(loop.store, "event", event)
    # An unrelated edit during downtime must survive recovery.
    custom = b"# local customization after the interrupted upgrade\n"
    (root / "tools/trace_tree.py").write_bytes(custom)
    try:
        result = sync_tools(loop.store, "astra", update_instructions=True)
        assert (root / "tools/trace_tree.py").read_bytes() == custom
        assert any(r["status"] == "preserved" for r in result["files"])
        assert not pending(loop.store)
        assert not loop.store.events("model.started")
        await loop.jobs.start()
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize(
    "kind,data",
    [
        ("turn.state", {"id": "t", "scope": "astra", "status": "prepared"}),
        ("job.state", {"id": "j", "status": "uncertain"}),
        ("model.started", {"id": "m"}),
    ],
)
def test_sync_refuses_unsettled_work(tmp_path, kind, data):
    loop = Loop(tmp_path, Scripted())
    try:
        loop.store.event(kind, "unfinished", data, key="unfinished")
        with pytest.raises(RuntimeError):
            sync_tools(loop.store)
        assert not loop.store.events("tools.sync_started")
    finally:
        loop.store.close()


def test_manifest_and_cli_upgrade_work_without_repository_history(tmp_path):
    assert known_versions()["tools/bundled/fork_self.py"]
    root = tmp_path / "workspace"
    loop = Loop(root, Scripted())
    (loop.agents.path("astra") / "tools/trace_search.py").unlink()
    loop.store.close()
    command = [sys.executable, "-m", "bloom41.cli", "--root", str(root), "tools", "sync", "astra"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["files"][0]["path"] == "tools/trace_search.py"
    assert data["files"][0]["status"] == "updated"
