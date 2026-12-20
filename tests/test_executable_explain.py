import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.store import digest
from test_delivery import done
from test_loop import call, final
from test_models_context import Scripted
from test_turn_provenance import dispatch


def entry(tool_name, **arguments):
    return {"name": tool_name, "arguments": arguments}


def batch(*entries):
    return call(
        "explain_self",
        {
            "explanation": "The source and the prior note may differ; inspect the specified originals so the next agent can understand the comparison.",
            "tools_calling": list(entries),
        },
        "batch",
    )


def runner(tmp_path, response=None):
    return Loop(tmp_path, Scripted(response), trusted_tools=sys.platform != "darwin")


def test_request_exposes_one_entry_point_and_the_actual_scoped_action_catalog(tmp_path):
    loop = runner(tmp_path)
    try:
        loop.agents.create("lead", "sol", "Own the result", principal=Actor("astra"))
        for actor in (Actor("astra"), Actor("lead"), Actor("terra-astra")):
            request, definitions = loop.context.request(actor, [])
            assert [t["name"] for t in request["tools"]] == ["explain_self"]
            assert request["parallel_tool_calls"] is False
            catalog = json.loads(request["instructions"].rsplit("\n", 1)[1])
            assert catalog == [d["schema"] for d in definitions if d["name"] != "explain_self"]
            assert ("create_agent" in {d["name"] for d in catalog}) == (actor == Actor("astra"))
        # A branch keeps the inherited request prefix and appends its reduced authority.
        request, definitions = loop.context.request(Actor("astra"), [])
        parent = request
        branch = loop.agents.fork(
            Actor("astra"),
            "branch-catalog",
            {"request": loop.store.put(request), "tools": definitions},
            "Inspect a source",
        )
        request, scoped = loop.context.request(branch, [])
        assert request["instructions"].count("Action catalog for explain_self.tools_calling") == 1
        assert request["instructions"] == parent["instructions"]
        assert "create_agent" not in {d["name"] for d in scoped}
        assert any(
            i.get("role") == "developer"
            and isinstance(i.get("content"), str)
            and i["content"].startswith("Current branch action capabilities:")
            for i in request["input"]
        )
        # Historical informational schemas still expose their original calling interface.
        path = loop.agents.path(Actor("lead")) / "tools/explain_self.py"
        path.write_text(
            "async def run(tool, explanation: str, tools_calling: list[str]):\n    return {}\n"
        )
        legacy, definitions = loop.context.request(Actor("lead"), [])
        assert legacy["tools"] == [d["schema"] for d in definitions]
    finally:
        loop.store.close()


def test_standalone_call_repair_points_to_executable_entries(tmp_path):
    loop = runner(tmp_path)
    try:
        turn = dispatch(
            loop,
            Actor("astra"),
            "standalone",
            [call("read_file", {"path": "work/source.txt"}, "read")],
        )
        assert "inside explain_self.tools_calling" in turn["protocol_error"]
        assert "actual tool calls in the same response" not in turn["protocol_error"]
        assert not loop.jobs.states()
    finally:
        loop.store.close()


async def test_one_native_call_executes_two_reads_and_returns_each_result(tmp_path):
    output = batch(
        entry("functions.read_file", path="work/a.txt"), entry("read_file", path="work/b.txt")
    )
    loop = runner(tmp_path, {"status": "completed", "output": [output]})
    owner = Actor("astra")
    root = loop.agents.path(owner)
    (root / "work/a.txt").write_text("First exact source")
    (root / "work/b.txt").write_text("Second exact source")
    loop.messages.deliver("user", owner.scope, "Compare the two originals", message_id="question")
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        turn = loop.turns(owner)[-1]
        assert not turn["idle"] and not turn.get("protocol_error")
        jobs = loop.jobs.states()
        assert [j["name"] for j in jobs] == ["explain_self", "read_file", "read_file"]
        assert all(j.get("batch") == jobs[0]["id"] and j["parent"] is None for j in jobs[1:])
        for job in jobs:
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        await loop.notify_jobs()
        assert {loop.store.json(loop.jobs.get(j["id"])["result"])["text"] for j in jobs[1:]} == {
            "First exact source",
            "Second exact source",
        }
        assert {p["metadata"]["job"] for p in loop.messages.pending(owner)} == {
            j["id"] for j in jobs[1:]
        }
        history = loop.context.history(owner)
        native = [i for i in history if i.get("type") == "function_call"]
        receipts = [i for i in history if i.get("type") == "function_call_output"]
        assert native == [output] and len(receipts) == 1
        assert [j["job"] for j in json.loads(receipts[0]["output"])["tools_calling"]] == [
            j["id"] for j in jobs[1:]
        ]
        assert len(loop.models.provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_fast_results_and_cancellation_do_not_wait_for_sibling_jobs(tmp_path):
    loop = runner(tmp_path)
    owner = Actor("astra")
    root = loop.agents.path(owner)
    (root / "work/source.txt").write_text("Ready evidence")
    (root / "tools/hold.py").write_text(
        'async def run(tool, label: str):\n    return await tool.request("hold_fixture", label=label)\n'
    )
    entered = {name: asyncio.Event() for name in ("a", "b")}
    release = {name: asyncio.Event() for name in entered}

    async def hold(actor, job, args):
        entered[args["label"]].set()
        await release[args["label"]].wait()
        return {"label": args["label"]}

    loop.jobs.handlers["hold_fixture"] = hold
    dispatch(
        loop,
        owner,
        "parallel",
        [
            batch(
                entry("hold", label="a"),
                entry("hold", label="b"),
                entry("read_file", path="work/source.txt"),
            )
        ],
    )
    jobs = loop.jobs.states()
    await loop.jobs.start()
    try:
        fast = next(j for j in jobs if j["name"] == "read_file")
        assert (await done(loop.jobs, fast["id"]))["status"] == "completed"
        await asyncio.wait_for(asyncio.gather(*(e.wait() for e in entered.values())), 3)
        await loop.notify_jobs()
        assert any(p["metadata"].get("job") == fast["id"] for p in loop.messages.pending(owner))
        holds = [j for j in jobs if j["name"] == "hold"]
        assert all(loop.jobs.get(j["id"])["status"] == "running" for j in holds)
        await loop.jobs.cancel(holds[0]["id"], reason="Cancel one independent batch entry")
        assert loop.jobs.get(holds[0]["id"])["status"] == "cancelled"
        assert loop.jobs.get(holds[1]["id"])["status"] == "running"
        release["b"].set()
        assert (await done(loop.jobs, holds[1]["id"]))["status"] == "completed"
        assert not loop.models.provider.requests
    finally:
        for event in release.values():
            event.set()
        await loop.jobs.close()
        loop.store.close()


async def test_wrapped_send_preserves_final_body_and_prepares_attachments_once(tmp_path):
    loop = runner(tmp_path)
    loop.agents.create("lead", "sol", "Check evidence", principal=Actor("astra"))
    owner = Actor("lead")
    (loop.agents.path(owner) / "work/source.txt").write_text("The original condition")
    body = "---\ntarget: astra\nkind: report\n---\nThe original source is attached."
    dispatch(
        loop,
        owner,
        "send",
        [
            batch(
                entry(
                    "send_message",
                    recipient="astra",
                    additional_content={"files": ["work/source.txt"]},
                )
            ),
            final(body),
        ],
    )
    jobs = loop.jobs.states()
    assert [j["name"] for j in jobs].count("send_message") == 1
    await loop.jobs.start()
    try:
        for job in jobs:
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        packages = loop.messages.pending("astra")
        assert len(packages) == 1 and loop.store.read(packages[0]["body"]).decode() == body
        assert any(
            loop.store.read(a["source"]) == b"The original condition"
            for a in packages[0]["attachments"]
        )
        trace = json.loads(
            loop.delivery.path(
                Actor("astra"), packages[0]["metadata"]["investigation_trace"]
            ).read_bytes()
        )
        decision = next(s for s in trace["steps"] if s["kind"] == "decision")
        assert decision["tools_calling"][0]["name"] == "send_message"
        assert decision["tools_calling"][0]["arguments"] == {
            "recipient": "astra",
            "content_kinds": ["files"],
        }
        await loop.notify_jobs()
        assert not loop.messages.pending(owner)
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_wrapped_forks_launch_together_and_sol_cannot_create_owners(tmp_path):
    loop = runner(tmp_path)
    loop.agents.create("lead", "sol", "Check evidence", principal=Actor("astra"))
    owner = Actor("lead")
    turn = dispatch(
        loop,
        owner,
        "forks",
        [
            batch(
                entry("fork_self", question="Check the source"),
                entry("fork_self", question="Check the calculation"),
                entry("create_agent", name="forbidden", responsibility="A second owner"),
            )
        ],
    )
    await loop.jobs.start()
    try:
        for job in loop.jobs.states():
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        branches = loop.store.events("branch.created")
        assert len(branches) == 2
        assert all(
            b["data"]["parent_scope"] == owner.scope
            and b["data"]["seed"]["request"] == turn["request"]
            for b in branches
        )
        assert "forbidden" not in {a["id"] for a in loop.agents.all()}
        assert any(
            "could not execute" in loop.store.read(p["body"]).decode()
            for p in loop.messages.pending(owner)
        )
        await loop.notify_jobs()
        assert sum(p["sender"] == "tool:fork_self" for p in loop.messages.pending(owner)) == 2
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_wrapped_memory_edit_has_exact_owning_model_approval(tmp_path):
    expected = digest(b"previous")
    output = batch(
        entry("edit_file", path="memory/L1.md", text="updated memory", expected_sha256=expected)
    )
    loop = runner(tmp_path, {"status": "completed", "output": [output]})
    owner = Actor("astra")
    path = loop.agents.path(owner) / "memory/L1.md"
    path.write_bytes(b"previous")
    loop.messages.deliver("user", owner.scope, "Update your exact memory", message_id="question")
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        await loop.advance(owner, loop.ready(owner))
        edit = next(j for j in loop.jobs.states() if j["name"] == "edit_file")
        assert (await done(loop.jobs, edit["id"]))["status"] == "completed"
        assert path.read_text() == "updated memory"
        assert loop.store.events("memory.accepted")[0]["data"]["approval_job"] == edit["id"]
        with pytest.raises(PermissionError):
            await loop.memory_api(owner, edit, {**edit["arguments"], "text": "unapproved bytes"})
        from bloom41 import reports

        trace = reports.build(loop.store, owner, loop.turn(edit["turn"]), "user", "send")
        assert "updated memory" not in json.dumps(trace)
        assert len(loop.models.provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_astra_can_create_a_persistent_owner_through_the_batch(tmp_path):
    loop = runner(tmp_path)
    dispatch(
        loop,
        Actor("astra"),
        "create",
        [
            batch(
                entry(
                    "create_agent", name="specialist", responsibility="Own a distinct deliverable"
                )
            )
        ],
    )
    await loop.jobs.start()
    try:
        job = next(j for j in loop.jobs.states() if j["name"] == "create_agent")
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert (
            loop.agents.get(Actor("specialist"))["responsibility"] == "Own a distinct deliverable"
        )
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_interrupted_batch_dispatch_recovers_once_with_frozen_sources(tmp_path, monkeypatch):
    loop = runner(tmp_path)
    owner = Actor("astra")
    root = loop.agents.path(owner)
    (root / "work/source.txt").write_text("Frozen reader evidence")
    output = batch(
        entry("bash", command="printf 'once\\n' >> effects.txt"),
        entry("read_file", path="work/source.txt"),
    )
    submit = loop.jobs.submit

    def interrupted(actor, name, *args, **kwargs):
        if name == "read_file":
            raise SystemExit("Simulated process loss before the second entry was recorded")
        return submit(actor, name, *args, **kwargs)

    monkeypatch.setattr(loop.jobs, "submit", interrupted)
    with pytest.raises(SystemExit):
        dispatch(loop, owner, "recover", [output])
    await loop.jobs.start()
    try:
        await loop.jobs.pump()
        assert not loop.jobs.running and not (root / "work/effects.txt").exists()
        (root / "tools/read_file.py").write_text(
            'async def run(tool, path: str):\n    raise RuntimeError("New source must not replace a frozen decision")\n'
        )
        monkeypatch.setattr(loop.jobs, "submit", submit)
        loop.dispatch(owner, loop.turn("recover"))
        for job in loop.jobs.states():
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        loop.dispatch(owner, loop.turn("recover"))
        await loop.jobs.pump()
        assert len(loop.jobs.states()) == 3
        assert (root / "work/effects.txt").read_text() == "once\n"
        assert (
            len([i for i in loop.context.history(owner) if i.get("type") == "function_call"]) == 1
        )
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize(
    "output",
    [
        [batch("read_file")],
        [batch({"name": "read_file"})],
        [batch({"name": "read_file", "arguments": "infer this"})],
        [batch(entry("explain_self", explanation="recursive", tools_calling=[]))],
        [
            batch(entry("edit_file", path="work/new.txt", text="once")),
            call("edit_file", {"path": "work/new.txt", "text": "twice"}, "duplicate"),
        ],
    ],
)
def test_incomplete_or_mixed_batch_cannot_execute(tmp_path, output):
    loop = runner(tmp_path)
    turn = dispatch(loop, Actor("astra"), "invalid", output)
    assert turn.get("protocol_error") and not loop.jobs.states()
    assert not (loop.agents.path("astra") / "work/new.txt").exists()
    assert len(loop.messages.pending("astra")) == 1
    loop.store.close()
