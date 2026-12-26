import json

import pytest

from bloom41.agents import Actor, Agents
from bloom41.messages import Messages
from bloom41.store import Store


def sample(store):
    agents = Agents(store)
    agents.bootstrap()
    agents.create("lead", "sol", "Research", principal=Actor("astra"))
    messages = Messages(store)
    messages.deliver("user", "astra", "Find the cobalt warranty", message_id="root")
    messages.deliver(
        "astra",
        "lead",
        "Investigate cobalt warranty",
        message_id="assignment",
        metadata={"origin": "root"},
    )
    request = store.put_payload(
        {
            "input": [{"role": "developer", "content": "hidden native prefix"}],
            "instructions": "original",
        }
    )
    turn = {
        "id": "turn-one",
        "scope": "lead",
        "origin": "root",
        "status": "prepared",
        "request": request,
    }
    prepared = store.event("turn.state", "turn-one", turn, key="prepared")
    store.event(
        "turn.explained",
        "lead",
        {
            "turn": "turn-one",
            "origin": "root",
            "explanation": store.put("Inspect cobalt exclusions", "text/plain"),
        },
        key="why",
    )
    store.event(
        "turn.state",
        "turn-one",
        {
            **turn,
            "status": "completed",
            "final": store.put("The warranty excludes flooding", "text/plain"),
        },
        key="completed",
    )
    agents.fork(
        Actor("lead"),
        "branch-one",
        {"turn": "turn-one", "request": request},
        "Inspect the exclusion",
    )
    source = store.put({"text": "private entity observation", "image_url": "opaque image payload"})
    job = {
        "id": "job-one",
        "agent": "lead",
        "name": "read_file",
        "status": "completed",
        "result": source,
    }
    store.event("job.state", "job-one", job, key="job:job-one")
    store.event("job.state", "job-one", {**job, "notified": True}, key="job-notified")
    store.event(
        "memory.accepted",
        "lead",
        {
            "path": "memory/entities/user.md",
            "source": store.put("# User preferences\nPrefers sourced answers", "text/markdown"),
        },
        key="entity",
    )
    return prepared


def projection(store):
    return {
        "tree": store.branch_tree("lead"),
        "tasks": store.task_rows("lead"),
        "astra": store.task_rows("astra"),
        "entities": store.entity_rows("lead"),
        "search": store.search_traces("lead", "cobalt"),
        "documents": [
            tuple(r) for r in store.db.execute("SELECT rowid,* FROM trace_fts ORDER BY rowid")
        ],
    }


def test_incremental_rebuild_and_database_loss_preserve_identical_projections(tmp_path):
    store = Store(tmp_path)
    turn = sample(store)
    before = projection(store)
    assert (
        store.read_trace("lead", "t" + str(turn["seq"]))["explanation"]
        == "Inspect cobalt exclusions"
    )
    assert not store.search_traces("lead", "hidden native prefix")
    assert len(store.task_rows("astra")) == len(store.task_rows("lead")) == 1
    assert len(store.db.execute("SELECT * FROM trace_fts WHERE kind='tool'").fetchall()) == 1
    store.sync(rebuild=True)
    assert projection(store) == before
    store.close()
    (tmp_path / "index.sqlite3").unlink()
    recovered = Store(tmp_path)
    try:
        assert projection(recovered) == before
        assert (
            recovered.db.execute(
                "SELECT value FROM schema_meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "2"
        )
    finally:
        recovered.close()


def test_private_tool_text_and_native_prompts_are_not_cross_owner_projections(tmp_path):
    store = Store(tmp_path)
    turn = sample(store)
    try:
        own = store.search_traces("lead", "private entity observation")
        assert own
        assert not store.search_traces("lead", "private entity observation", shared=True)
        assert store.search_traces("lead", "cobalt", shared=True)
        with pytest.raises(PermissionError):
            store.read_trace("lead", own[0]["ref_id"], shared=True)
        with pytest.raises(PermissionError):
            store.read_trace("lead", "t" + str(turn["seq"]), "raw", shared=True)
        with pytest.raises(PermissionError):
            store.read_trace("astra", "t" + str(turn["seq"]))
    finally:
        store.close()


def test_unavailable_archive_does_not_prevent_metadata_rebuild(tmp_path):
    store = Store(tmp_path)
    sample(store)
    message = store.by_key("message-prepare:assignment")
    ref = message["data"]["body"]
    path = store.objects / ref["sha256"]
    raw = path.read_bytes()
    path.unlink()
    try:
        store.sync(rebuild=True)
        result = store.read_trace("astra", "m" + str(message["seq"]))
        assert result["unavailable"]
        assert store.task_rows("lead")[0]["task_id"] == "root"
        path.write_bytes(raw)
        store.sync(rebuild=True)
        assert "cobalt" in store.read_trace("astra", "m" + str(message["seq"]))["text"]
    finally:
        store.close()
