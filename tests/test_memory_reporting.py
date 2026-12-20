import json

from bloom41.loop import Loop
from bloom41.memory import Memory, Repository
from bloom41.reports import arguments_view, build, private_sources
from test_executable_explain import batch, entry
from test_loop import final
from test_models_context import Scripted
from test_task_memory_scopes import team
from test_turn_provenance import dispatch


def test_memory_activity_keeps_operations_but_excludes_note_bodies_and_queries():
    args = {
        "operation": "publish",
        "owner": "lead",
        "revision": "m12",
        "query": "A private lookup",
        "changes": [
            {"path": "L0.md", "text": "A private self note"},
            {"record": {"title": "Private draft title", "details": "Private detail"}},
        ],
    }
    view = arguments_view("memory", args)
    assert view["operation"] == "publish" and view["changed_paths"] == ["L0.md", "new L1 record"]
    assert "private" not in json.dumps(view).lower()


def test_complete_outgoing_activity_trace_does_not_copy_memory_action_content(tmp_path):
    loop = Loop(tmp_path, Scripted(), memory_format="semantic")
    try:
        _, lead, _, _ = team(loop)
        turn = dispatch(
            loop,
            lead,
            "memory-turn",
            [
                batch(
                    entry(
                        "memory",
                        operation="publish",
                        revision=Repository(loop.store, "lead").version()["revision"],
                        changes=[{"path": "L0.md", "text": "PRIVATE CONTENT FIXTURE"}],
                    )
                ),
                final("---\ntarget: astra\n---\nPublic progress."),
            ],
            origin="question",
        )
        trace = build(loop.store, lead, turn, "astra", "not-this-job")
        assert "PRIVATE CONTENT FIXTURE" not in json.dumps(trace)
        assert any(step.get("tool") == "memory" for step in trace["steps"])
    finally:
        loop.store.close()


def test_git_notes_and_memory_results_stay_out_of_automatic_reading_forwarding(tmp_path):
    loop = Loop(tmp_path, Scripted(), memory_format="semantic")
    try:
        _, lead, _, _ = team(loop)
        memory, repo = Memory(loop.store), Repository(loop.store, "lead")
        memory.publish(
            lead,
            "lead",
            repo.version()["revision"],
            [
                {"path": "L0.md", "text": "Private identity"},
                {"path": "L2/lesson.md", "text": "Scoped lesson"},
            ],
            operation="memory-publication",
        )
        row = loop.store.latest("memory.published", "lead")
        expected = {ref["sha256"] for ref in row["data"]["files"].values()}
        public = loop.store.put("Public captured evidence", "text/plain")
        first = private_sources(loop.store)
        assert expected <= first and public["sha256"] not in first
        first.clear()
        result = loop.store.put({"path": "L0.md", "text": "Private identity"})
        loop.store.event(
            "job.state",
            "fixture-memory-read",
            {"name": "memory", "result": result},
            key="fixture-memory-read",
        )
        assert expected | {result["sha256"]} <= private_sources(loop.store)
        loop.store.sync(rebuild=True)
        assert expected | {result["sha256"]} <= private_sources(loop.store)
    finally:
        loop.store.close()
