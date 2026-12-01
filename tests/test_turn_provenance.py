import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.evidence import SearchResult
from bloom41.loop import Loop
from bloom41.models import final_text
from bloom41.store import digest, encoded
from bloom41 import reports, turn_notes
from test_delivery import done
from test_loop import call, final
from test_models_context import Scripted


def dispatch(loop, actor, ident, output, *, origin="question", required=True, inputs=()):
    request, tools = loop.context.request(actor, [loop.package(i) for i in inputs])
    response = {"status": "completed", "output": output}
    turn = loop.save_turn(
        {
            "id": ident,
            "agent": actor.agent,
            "branch": actor.branch,
            "scope": actor.scope,
            "origin": origin,
            "reply_to": "astra" if actor.agent != "astra" else "user",
            "status": "responded",
            "input_ids": list(inputs),
            "input_start": len(request["input"]) - len(inputs),
            "request": loop.store.put(request),
            "tools": tools,
            "response": loop.store.put(response),
            "final": loop.store.put(final_text(response), "text/plain"),
            "requires_explanation": required,
        }
    )
    loop.dispatch(actor, turn)
    return loop.turn(ident)


def note(
    explanation="I will read this specific file to check the original qualification before reporting.",
    *,
    wait=False,
    tools_calling=(),
):
    return call(
        "explain_self",
        {
            "explanation": explanation,
            **({"wait": True} if wait else {}),
            **({"tools_calling": list(tools_calling)} if tools_calling is not None else {}),
        },
        "why",
    )


@pytest.mark.parametrize(
    "prefix",
    [
        [],
        [call("explain_self", {"explanation": " "}, "why")],
        [call("explain_self", {"extra": "invented field"}, "why")],
        [call("explain_self", {"explanation": "Inspect the file."}, "why")],
        [
            call(
                "explain_self",
                {"explanation": "Inspect the file.", "tools_calling": "read_file"},
                "why",
            )
        ],
        [call("explain_self", {"explanation": "Inspect the file.", "tools_calling": [42]}, "why")],
    ],
)
def test_missing_or_invalid_note_rejects_whole_batch_before_effects(tmp_path, prefix):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    original = "---\ntarget: user\n---\nThis body remains an original, but is not sent with invalid actions."
    turn = dispatch(
        loop,
        actor,
        "bad",
        [
            *prefix,
            call("edit_file", {"path": "work/new.txt", "text": "side effect"}, "write"),
            call("bash", {"command": "false"}, "command"),
            final(original),
        ],
    )
    assert turn["protocol_error"] and turn["status"] == "completed"
    assert not loop.store.events("job.state")
    assert not (loop.agents.path(actor) / "work/new.txt").exists()
    assert not loop.messages.pending("user")
    assert len(loop.messages.pending("astra")) == 1
    assert loop.store.read(turn["final"]).decode() == original
    assert all(
        json.loads(i["output"])["status"] == "not_executed"
        for i in loop.context.history(actor)
        if i.get("type") == "function_call_output"
    )
    loop.store.close()


def test_note_must_precede_actions_and_declares_exact_arguments(tmp_path):
    loop = Loop(tmp_path, Scripted())
    action = call("read_file", {"path": "work/source.txt", "start": 3, "end": 8}, "read")
    dispatch(loop, Actor("astra"), "wrong-order", [action, note()])
    assert not loop.store.events("job.state")
    detailed = (
        "The qualification is on lines3–8; checking that range preserves the date and condition. "
        * 300
    )
    dispatch(loop, Actor("astra"), "valid", [note(detailed), action])
    row = loop.store.by_key("turn-explained:valid")
    assert loop.store.read(row["data"]["explanation"]).decode() == detailed
    assert loop.store.json(row["data"]["actions"]) == [action]
    assert row["data"]["tools_calling"] == []
    assert row["seq"] < min(e["seq"] for e in loop.store.events("job.state"))
    assert any(
        json.loads(item["arguments"])["explanation"] == detailed
        for item in loop.context.history(Actor("astra"))
        if item.get("name") == "explain_self"
    )
    assert (loop.agents.path("astra") / "outbound/valid/explanation.txt").read_text() == detailed
    loop.store.close()


def test_note_announcing_work_without_actions_is_repaired_and_visible_in_trail(tmp_path):
    loop = Loop(tmp_path, Scripted())
    owner = actor(loop)
    turn = dispatch(
        loop,
        owner,
        "intent-only",
        [note("I will inspect the source next.")],
    )
    assert "Include the actual tool calls" in turn["protocol_error"]
    assert not loop.jobs.states()
    assert len(loop.messages.pending(owner)) == 1
    report = dispatch(
        loop,
        owner,
        "report",
        [final("---\ntarget: astra\nkind: report\n---\nNo source was inspected.")],
    )
    trace = reports.build(loop.store, owner, report, "astra", "send")
    assert trace["counts"]["protocol_repairs"] == 1
    repair = next(s for s in trace["steps"] if s["kind"] == "protocol_repair")
    assert repair["actions_executed"] is False
    loop.store.close()


def test_frozen_note_tool_without_wait_retains_original_note_only_contract(tmp_path):
    loop = Loop(tmp_path, Scripted())
    owner = Actor("astra")
    path = loop.agents.path(owner) / "tools/explain_self.py"
    path.write_text(
        'NOTIFY_ON_SUCCESS = False\nasync def run(tool, explanation: str):\n    return await tool.request("explain_self", explanation=explanation)\n'
    )
    turn = dispatch(
        loop,
        owner,
        "old-note",
        [note("An old contract permits this note alone.", tools_calling=None)],
    )
    assert "protocol_error" not in turn and turn["idle"]
    assert [j["name"] for j in loop.jobs.states()] == ["explain_self"]
    declaration = loop.store.by_key("turn-explained:old-note")["data"]
    recovered = {**turn, "id": "old-recorded-note"}
    old_data = {k: v for k, v in declaration.items() if k != "wait"}
    old_data["turn"] = recovered["id"]
    loop.store.event(
        "turn.explained", owner.scope, old_data, key="turn-explained:old-recorded-note"
    )
    saved = loop.store.by_key("turn-explained:old-recorded-note")
    assert (
        turn_notes.prepare(
            loop.store,
            owner,
            recovered,
            [note("An old contract permits this note alone.", tools_calling=None)],
            loop.agents.path(owner),
            lambda text: text,
        )
        is None
    )
    assert loop.store.by_key("turn-explained:old-recorded-note") == saved
    loop.store.close()


@pytest.mark.parametrize("intended", [["read_file"], ["bash"], []])
async def test_intended_names_are_a_note_not_an_executable_batch(tmp_path, intended):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    owner = Actor("astra")
    root = loop.agents.path(owner)
    # This already-published schema remains informational when replayed.
    (root / "tools/explain_self.py").write_text(
        'INTERACTIVE = True\nNOTIFY_ON_SUCCESS = False\nasync def run(tool, explanation: str, tools_calling: list[str], wait: bool = False):\n    return await tool.request("explain_self", explanation=explanation, tools_calling=tools_calling, wait=wait)\n'
    )
    (root / "work/first.txt").write_text("First exact source")
    (root / "work/second.txt").write_text("Second exact source")
    turn = dispatch(
        loop,
        owner,
        "reads",
        [
            note("The files appear to disagree; inspect both originals.", tools_calling=intended),
            call("read_file", {"path": "work/first.txt"}, "first"),
            call("read_file", {"path": "work/second.txt"}, "second"),
        ],
    )
    assert not turn.get("protocol_error")
    jobs = loop.jobs.states()
    assert [j["name"] for j in jobs] == ["explain_self", "read_file", "read_file"]
    await loop.jobs.start()
    try:
        for job in jobs:
            settled = await done(loop.jobs, job["id"])
            assert settled["status"] == "completed", settled
        texts = {
            loop.store.json(loop.jobs.get(j["id"])["result"])["text"]
            for j in jobs
            if j["name"] == "read_file"
        }
        assert texts == {"First exact source", "Second exact source"}
        trace = reports.build(loop.store, owner, turn, "user", "send")
        decision = next(s for s in trace["steps"] if s["kind"] == "decision")
        assert decision["tools_calling"] == intended
        with pytest.raises(PermissionError):
            await loop.explanation_api(
                owner, jobs[0], {**jobs[0]["arguments"], "tools_calling": ["forged"]}
            )
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_frozen_wait_schema_without_tool_list_still_acknowledges(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    owner = Actor("astra")
    (loop.agents.path(owner) / "tools/explain_self.py").write_text(
        'NOTIFY_ON_SUCCESS = False\nasync def run(tool, explanation: str, wait: bool = False):\n    return await tool.request("explain_self", explanation=explanation, wait=wait)\n'
    )
    turn = dispatch(
        loop, owner, "old-wait", [note("Waiting for a reply.", wait=True, tools_calling=None)]
    )
    assert turn["idle"] and not turn.get("protocol_error")
    assert "tools_calling" not in loop.store.by_key("turn-explained:old-wait")["data"]
    await loop.jobs.start()
    try:
        assert (await done(loop.jobs, loop.jobs.states()[0]["id"]))["status"] == "completed"
        await loop.notify_jobs()
        assert not loop.messages.pending(owner) and not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_note_only_parks_and_acknowledges_without_model_or_owner_wake(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    turn = dispatch(
        loop,
        actor,
        "wait",
        [note("All useful work is pending; no further tool action is justified now.", wait=True)],
    )
    assert turn["idle"]
    job = loop.jobs.states()[0]
    assert job["name"] == "explain_self" and job["wake"] is False
    await loop.jobs.start()
    try:
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        await loop.notify_jobs()
        assert not loop.messages.pending("astra")
        assert not loop.models.provider.requests
        with pytest.raises(PermissionError):
            await loop.explanation_api(actor, {**job, "id": "forged"}, job["arguments"])
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_saved_legacy_turns_keep_their_original_contract(tmp_path):
    loop = Loop(tmp_path, Scripted())
    turn = dispatch(
        loop,
        Actor("astra"),
        "old",
        [call("read_file", {"path": "work/old.txt"}, "read")],
        required=False,
    )
    assert "protocol_error" not in turn
    assert [j["name"] for j in loop.jobs.states()] == ["read_file"]
    assert not loop.store.events("turn.explained")
    loop.store.close()


def actor(loop):
    loop.agents.create("lead", "sol", "Own evidence and synthesis", principal=Actor("astra"))
    return Actor("lead")


async def test_report_attaches_material_finding_and_trace_without_changing_body(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    owner = actor(loop)
    source = loop.store.put("A required tenant condition remains unsatisfied.", "text/plain")
    loop.store.expose(source, loop.agents.path(owner))
    doc = "source:" + source["sha256"]
    result = SearchResult.create(
        "Check the partnership",
        {
            "source_id": doc,
            "summary": "The tenant condition remains unsatisfied.",
            "passages": [
                {"text": "A required tenant condition remains unsatisfied.", "source": doc}
            ],
            "reference_files": [doc],
            "limitations": ["Primary filing not yet checked"],
        },
    )
    dispatch(
        loop,
        owner,
        "research",
        [
            note("This source may qualify the thesis; inspect the condition."),
            call("read_file", {"path": doc}, "source"),
        ],
    )
    job = next(j for j in loop.jobs.states() if j["name"] == "read_file")
    await loop.delivery.attach_value(owner, job, {"name": "reading.json", "value": result.record()})
    body = "---\ntarget: astra\nkind: report\n---\nA funding development was announced."
    dispatch(loop, owner, "report", [final(body)])
    await loop.jobs.start()
    try:
        send = next(j for j in loop.jobs.states() if j["name"] == "send_message")
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        package = loop.messages.pending("astra")[0]
        assert loop.store.read(package["body"]).decode() == body
        ref = package["metadata"]["investigation_trace"]
        trace = json.loads(loop.delivery.path(Actor("astra"), ref).read_bytes())
        assert trace["findings"][0]["finding"] == "The tenant condition remains unsatisfied."
        assert trace["findings"][0]["limitations"] == ["Primary filing not yet checked"]
        assert loop.delivery.path(Actor("astra"), result.result_id).read_bytes() == result.data
        assert "remains unsatisfied" not in json.dumps(loop.context.content(package))
        assert "read_file" in json.dumps(loop.context.content(package))
        assert any(s["kind"] == "decision" for s in trace["steps"])
        assert not loop.models.provider.requests
        assert not loop.turn("report").get("closed")
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_trace_freezes_pending_status_and_excludes_other_tasks_and_private_edits(tmp_path):
    loop = Loop(tmp_path, Scripted())
    owner = actor(loop)
    dispatch(
        loop,
        owner,
        "old-task",
        [note("Unrelated old task"), call("read_file", {"path": "old.txt"}, "read")],
        origin="other",
    )
    dispatch(
        loop,
        owner,
        "current",
        [
            note("Explain the precise edit, while keeping private memory local."),
            call(
                "edit_file",
                {
                    "path": "memory/L1.md",
                    "text": "PRIVATE MEMORY CONTENT",
                    "expected_sha256": "a" * 64,
                },
                "edit",
            ),
        ],
    )
    report = loop.turn("current")
    first = reports.build(loop.store, owner, report, "astra", "send")
    serialized = json.dumps(first)
    assert "Unrelated old task" not in serialized and "PRIVATE MEMORY CONTENT" not in serialized
    assert first["counts"]["pending"] == 1
    assert first["counts"]["decisions"] == 1
    jobs = [j for j in loop.jobs.states() if j["turn"] == "current" and j["name"] != "explain_self"]
    loop.jobs.state(jobs[0]["id"], "failed", error="Later outcome")
    assert reports.build(loop.store, owner, report, "astra", "send") == first
    assert not loop.store.events("model.started")
    loop.store.close()


async def test_parent_report_links_child_trace_with_its_existing_grants(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    owner = actor(loop)
    dispatch(
        loop,
        owner,
        "parent",
        [
            note(
                "The independent evidence question is being delegated by the test fixture.",
                wait=True,
            )
        ],
    )
    child = loop.agents.fork(
        owner,
        "branch-child",
        {
            "request": loop.turn("parent")["request"],
            "tools": loop.turn("parent")["tools"],
            "turn": "parent",
        },
        "Check one condition",
    )
    child_turn = dispatch(
        loop,
        child,
        "child-report",
        [final("---\ntarget: lead\nkind: report\n---\nCondition remains open.")],
    )
    send = next(
        j
        for j in loop.jobs.states()
        if j["turn"] == child_turn["id"] and j["name"] == "send_message"
    )
    await loop.delivery.publish_message(child, send, {"recipient": "lead"})
    child_package = loop.messages.pending("lead")[0]
    parent_turn = dispatch(
        loop,
        owner,
        "parent-report",
        [final("---\ntarget: astra\nkind: report\n---\nChild findings integrated.")],
        inputs=[child_package["id"]],
    )
    parent_job = next(
        j
        for j in loop.jobs.states()
        if j["turn"] == parent_turn["id"] and j["name"] == "send_message"
    )
    await loop.delivery.publish_message(owner, parent_job, {"recipient": "astra"})
    package = loop.messages.pending("astra")[0]
    trace = json.loads(
        loop.delivery.path(Actor("astra"), package["metadata"]["investigation_trace"]).read_bytes()
    )
    child_ref = trace["forks"][0]["reports"][0]["trace"]
    assert child_ref == child_package["metadata"]["investigation_trace"]
    assert (
        json.loads(loop.delivery.path(Actor("astra"), child_ref).read_bytes())["sender"]
        == child.scope
    )
    assert not loop.models.provider.requests
    loop.store.close()


@pytest.mark.parametrize("intent_only", [False, True])
async def test_actual_turn_repairs_envelope_once_without_replaying_actions(tmp_path, intent_only):
    class RawProvider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            return self.result, []

    action = call("edit_file", {"path": "work/once.txt", "text": "one execution"}, "write")
    provider = RawProvider(
        {
            "status": "completed",
            "output": [note("I will write the file next.")] if intent_only else [action],
        }
    )
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.models.grant(3)
    owner = Actor("astra")
    loop.messages.deliver("user", "astra", "Write a checked file once", message_id="question")
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        assert not loop.jobs.states()
        assert len(loop.messages.pending(owner)) == 1
        provider.result = {
            "status": "completed",
            "output": [
                note(
                    "Use edit_file to create the requested file with the exact supplied content; the earlier batch did not execute."
                ),
                action,
            ],
        }
        await loop.advance(owner, loop.ready(owner))
        write = next(j for j in loop.jobs.states() if j["name"] == "edit_file")
        assert (await done(loop.jobs, write["id"]))["status"] == "completed"
        await loop.notify_jobs()
        provider.result = {
            "status": "completed",
            "output": [final("---\ntarget: user\n---\nThe requested file was written.")],
        }
        await loop.advance(owner, loop.ready(owner))
        send = next(j for j in loop.jobs.states() if j["name"] == "send_message")
        assert (await done(loop.jobs, send["id"]))["status"] == "completed"
        assert len(provider.requests) == 3
        assert len([j for j in loop.jobs.states() if j["name"] == "edit_file"]) == 1
        assert (loop.agents.path(owner) / "work/once.txt").read_text() == "one execution"
        assert len(loop.messages.pending("user")) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_reader_receives_broader_objective_and_preserves_it_with_reading(tmp_path):
    from test_models_context import reply

    provider = Scripted(
        reply(
            json.dumps(
                {
                    "relevant": True,
                    "summary": "A condition qualifies the announced funding.",
                    "passages": [{"start_line": 1, "end_line": 1}],
                    "summaries": [],
                    "limitations": [],
                }
            )
        )
    )
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    owner = Actor("astra")
    objective = (
        "Explain the financial mechanism and material conditions, not just the announcement."
    )
    loop.messages.deliver("user", "astra", objective, message_id="question")
    loop.models.grant(1)
    dispatch(
        loop,
        owner,
        "read",
        [note("The fixture will supply a scoped reader next.", wait=True)],
        inputs=["question"],
    )
    path = loop.agents.path(owner) / "work/source.txt"
    path.write_text("The tenant condition remains unsatisfied.")
    job = loop.jobs.submit(
        owner, "extract", {"path": str(path), "question": "What condition is named?"}, turn="read"
    )
    await loop.jobs.start()
    try:
        result = await done(loop.jobs, job["id"])
        assert result["status"] == "completed", result
        assert objective in json.dumps(provider.requests[0], ensure_ascii=False)
        value = loop.store.json(result["result"])
        assert value["reader_provenance"][0]["overall_objective"] == objective
        assert len(provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_automatic_timeline_does_not_forward_private_memory_readings(tmp_path):
    loop = Loop(tmp_path, Scripted())
    owner = actor(loop)
    path = loop.agents.path(owner) / "memory/L1.md"
    path.write_text("Private owner memory fixture")
    dispatch(
        loop,
        owner,
        "memory-read",
        [
            note("Consult my existing context before selecting evidence."),
            call("read_file", {"path": "memory/L1.md"}, "read"),
        ],
    )
    job = next(j for j in loop.jobs.states() if j["name"] == "read_file")
    source = await loop.delivery.attach_file(
        owner, job, {"path": "memory/L1.md", "reference": True}
    )
    value = SearchResult.create(
        "Prior context",
        {
            "source_id": source["source_id"],
            "summary": "Private owner memory fixture",
            "reference_files": [source["source_id"]],
        },
    )
    await loop.delivery.attach_value(owner, job, {"name": "reading.json", "value": value.record()})
    trace = reports.build(loop.store, owner, loop.turn("memory-read"), "astra", "send")
    assert trace["counts"]["private_readings_excluded"] == 1
    assert not trace["findings"] and not trace["reference_files"]
    assert "Private owner memory fixture" not in json.dumps(trace)
    assert not loop.models.provider.requests
    loop.store.close()
