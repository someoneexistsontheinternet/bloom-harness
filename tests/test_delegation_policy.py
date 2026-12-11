import asyncio
import json
import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_delivery import done
from test_executable_explain import batch, entry
from test_models_context import Scripted, reply
from test_turn_provenance import dispatch


def child(loop):
    owner = Actor("lead")
    loop.agents.create(owner.agent, "sol", "Research", principal=Actor("astra"))
    request, definitions = loop.context.request(owner, [])
    branch = loop.agents.fork(
        owner,
        "branch-first",
        {"request": loop.store.put(request), "tools": definitions},
        "Own the source comparison",
    )
    return owner, branch


@pytest.mark.parametrize("policy", ["flat", "recursive"])
def test_policy_controls_actual_catalog_and_creation_authority(tmp_path, monkeypatch, policy):
    monkeypatch.setattr("bloom41.agents.DELEGATION_POLICY", policy)
    loop = Loop(tmp_path, Scripted())
    try:
        owner, branch = child(loop)
        request, definitions = loop.context.request(branch, [])
        names = {d["name"] for d in definitions}
        assert ("fork_self" in names) == (policy == "recursive")
        assert "create_agent" not in names
        assert "Delegation policy: " + policy in json.dumps(request["input"])
        assert "fork_self" in {d["name"] for d in loop.context.tools(owner)}
        seed = {"request": loop.store.put(request), "tools": definitions}
        if policy == "flat":
            with pytest.raises(PermissionError, match="delegation policy"):
                loop.agents.fork(branch, "grandchild", seed, "Investigate A1")
            with pytest.raises(PermissionError, match="delegation policy"):
                loop.jobs.submit(branch, "fork_self", {"question": "Investigate A1"})
            assert len(loop.store.events("branch.created")) == 1
        else:
            grandchild = loop.agents.fork(branch, "grandchild", seed, "Investigate A1")
            assert (
                loop.store.latest("branch.created", grandchild.scope)["data"]["parent_scope"]
                == branch.scope
            )
            assert loop.agents.terra(grandchild) != loop.agents.terra(branch)
            assert "fork_self" in {d["name"] for d in loop.context.tools(grandchild)}
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_recursive_tool_child_returns_while_parent_does_other_work(tmp_path, monkeypatch):
    monkeypatch.setattr("bloom41.agents.DELEGATION_POLICY", "recursive")
    started, release = asyncio.Event(), asyncio.Event()

    class Provider:
        simulated = True

        async def generate(self, request):
            context = next(
                i["content"]
                for i in reversed(request["input"])
                if i.get("role") == "developer"
                and isinstance(i.get("content"), str)
                and i["content"].startswith("Temporary self-fork.")
            )
            if "Investigate only: Independent child evidence" in context:
                started.set()
                await release.wait()
                return reply("A supported child finding"), []
            return {
                "status": "completed",
                "output": [
                    batch(
                        entry(
                            "edit_file",
                            path="work/independent.txt",
                            text="Parent completed distinct work",
                        )
                    )
                ],
            }, []

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    owner, parent = child(loop)
    await loop.jobs.start()
    pending = None
    try:
        turn = dispatch(
            loop,
            parent,
            "make-child",
            [batch(entry("fork_self", question="Independent child evidence"))],
        )
        fork_job = next(j for j in loop.jobs.states() if j["name"] == "fork_self")
        assert (await done(loop.jobs, fork_job["id"]))["status"] == "completed"
        created = loop.store.events("branch.created")[-1]
        assert created["data"]["parent_scope"] == parent.scope
        assert created["data"]["seed"]["request"] == turn["request"]
        grandchild = Actor(owner.agent, created["subject"])
        loop.models.grant(2)
        pending = asyncio.create_task(loop.advance(grandchild, loop.ready(grandchild)))
        await asyncio.wait_for(started.wait(), 10)
        loop.messages.deliver(
            owner.scope, parent.scope, "Continue your distinct work", message_id="next"
        )
        await loop.advance(parent, loop.ready(parent))
        edit = next(j for j in loop.jobs.states() if j["name"] == "edit_file")
        assert (await done(loop.jobs, edit["id"]))["status"] == "completed"
        assert (
            loop.agents.path(parent) / "work/independent.txt"
        ).read_text() == "Parent completed distinct work"
        assert not pending.done()
        release.set()
        await asyncio.wait_for(pending, 10)
        delivery = next(
            j
            for j in loop.jobs.states()
            if j["name"] == "send_message" and j.get("branch") == grandchild.scope
        )
        assert (await done(loop.jobs, delivery["id"]))["status"] == "completed"
        packets = [p for p in loop.messages.pending(parent) if p["sender"] == grandchild.scope]
        assert len(packets) == 1
        assert loop.store.read(packets[0]["body"]).decode() == "A supported child finding"
        assert packets[0]["metadata"]["activity_trace"]
        assert (
            len(loop.store.events("model.started"))
            == len(loop.store.events("model.completed"))
            == 2
        )
    finally:
        release.set()
        if pending:
            await asyncio.gather(pending, return_exceptions=True)
        await loop.jobs.close()
        loop.store.close()
