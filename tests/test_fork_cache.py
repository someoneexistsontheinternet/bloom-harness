"""Forks inherit a cache-compatible prefix without inheriting parent authority."""

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_models_context import Scripted


def fork(loop, actor, name="branch-cache"):
    request, tools = loop.context.request(actor, [])
    seed = {"request": loop.store.put(request), "tools": tools}
    branch = loop.agents.fork(actor, name, seed, "Inspect the supplied evidence")
    return request, branch, seed


def capabilities(request):
    return [
        i["content"]
        for i in request["input"]
        if i.get("role") == "developer"
        and isinstance(i.get("content"), str)
        and i["content"].startswith("Current branch action capabilities:")
    ]


@pytest.mark.parametrize("name", ["astra", "lead"])
def test_first_fork_preserves_instructions_tools_and_every_inherited_item(tmp_path, name):
    loop = Loop(tmp_path, Scripted())
    actor = Actor(name)
    try:
        if name != "astra":
            loop.agents.create(name, "sol", "Investigate", principal=Actor("astra"))
        loop.context.append(
            actor,
            [
                {"role": "user", "content": "A retained observation."},
                {"type": "reasoning", "encrypted_content": "opaque fixture"},
            ],
            key="test-history",
        )
        parent, child, _ = fork(loop, actor)
        request, definitions = loop.context.request(child, [])
        assert request["instructions"] == parent["instructions"]
        assert request["tools"] == parent["tools"]
        assert request["input"][: len(parent["input"])] == parent["input"]
        assert not {"fork_self", "create_agent"} & {d["name"] for d in definitions}
        assert "fork_self" not in capabilities(request)[-1]
        assert "create_agent" not in capabilities(request)[-1]
        with pytest.raises(PermissionError):
            loop.jobs.submit(child, "fork_self", {"question": "Another question"})
        with pytest.raises(PermissionError):
            loop.jobs.submit(child, "create_agent", {"name": "other", "responsibility": "Other"})
        with pytest.raises(PermissionError):
            loop.agents.fork(child, "grandchild", {}, "Forbidden recursive creation")
        assert len(loop.store.events("branch.created")) == 1
    finally:
        loop.store.close()


def test_branch_tool_edits_and_reversion_append_notices_without_rewriting_prefix(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        parent, child, _ = fork(loop, Actor("astra"))
        first, _ = loop.context.request(child, [])
        initial = capabilities(first)[-1]
        loop.context.append(child, [{"role": "developer", "content": initial}], key="first-notice")
        path = loop.agents.path(child) / "tools/variant.py"
        path.write_text(
            'async def run(tool, text: str):\n    """A changed branch action."""\n    return text\n'
        )
        second, definitions = loop.context.request(child, [])
        changed = capabilities(second)[-1]
        assert changed != initial and "variant" in changed
        assert "A changed branch action" in changed
        assert any(d["name"] == "variant" for d in definitions)
        assert second["instructions"] == parent["instructions"]
        loop.context.append(
            child, [{"role": "developer", "content": changed}], key="changed-notice"
        )
        repeated, _ = loop.context.request(child, [])
        assert capabilities(repeated) == [initial, changed]
        path.unlink()
        reverted, _ = loop.context.request(child, [])
        assert capabilities(reverted) == [initial, changed, initial]
        assert reverted["instructions"] == parent["instructions"]
    finally:
        loop.store.close()


def test_recovery_keeps_the_pinned_fork_prefix_and_permissions(tmp_path):
    loop = Loop(tmp_path, Scripted())
    parent, child, seed = fork(loop, Actor("astra"))
    before, _ = loop.context.request(child, [])
    loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    try:
        recovered = reopened.agents.fork(
            Actor("astra"), child.branch, seed, "Inspect the supplied evidence"
        )
        after, _ = reopened.context.request(recovered, [])
        assert before == after
        assert after["instructions"] == parent["instructions"]
        assert len(reopened.store.events("branch.created")) == 1
        assert not reopened.agents.can_fork(recovered)
    finally:
        reopened.store.close()


def test_legacy_branch_without_new_policy_keeps_its_original_catalog_semantics(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        actor = Actor("astra")
        parent, tools = loop.context.request(actor, [])
        seed = {"request": loop.store.put(parent), "tools": tools}
        old = {"owner": "astra", "parent_scope": "astra", "seed": seed, "question": "Old fork"}
        loop.store.event("branch.created", "legacy", old, key="branch:legacy")
        child = loop.agents.fork(actor, "legacy", seed, "Old fork")
        request, _ = loop.context.request(child, [])
        assert request["instructions"] != parent["instructions"]
        assert '"name":"create_agent"' not in request["instructions"]
        assert not capabilities(request)
        assert loop.store.latest("branch.created", "legacy")["data"] == old
    finally:
        loop.store.close()


def test_existing_view_metadata_is_not_rewritten_for_an_identical_native_request(tmp_path):
    first = Loop(tmp_path / "first", Scripted())
    second = Loop(tmp_path / "second", Scripted())
    actor = Actor("astra")
    try:
        request, _ = first.context.request(actor, [])
        ref = second.store.put(request)
        legacy = {
            "request": ref,
            "base_instructions": first.context.snapshot(actor)["data"]["instructions"],
            "readings": [],
            "new_readings": [],
            "activity": {},
            "new_activity": {},
        }
        key = "context-view:" + ref["sha256"]
        second.store.event("context.view", actor.scope, legacy, key=key)
        replay, _ = second.context.request(actor, [])
        assert replay == request
        assert second.store.by_key(key)["data"] == legacy
    finally:
        first.store.close()
        second.store.close()


def test_owner_tool_changes_append_and_survive_restart_without_changing_native_prefix(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    first, _ = loop.context.request(actor, [])
    path = loop.agents.path(actor) / "tools/variant.py"
    path.write_text(
        'async def run(tool, value: str):\n    """Inspect a variant."""\n    return value\n'
    )
    second, definitions = loop.context.request(actor, [])
    assert second["instructions"] == first["instructions"]
    assert second["tools"] == first["tools"]
    assert second["input"][: len(first["input"])] == first["input"]
    assert "Inspect a variant" in second["input"][-1]["content"]
    assert "variant" in {d["name"] for d in definitions}
    loop.context.append(actor, second["input"][len(first["input"]) :], key="used-notice")
    parent, child, _ = fork(loop, actor)
    child_request, _ = loop.context.request(child, [])
    assert child_request["instructions"] == first["instructions"]
    assert child_request["tools"] == first["tools"]
    assert child_request["input"][: len(parent["input"])] == parent["input"]
    loop.store.close()

    loop = Loop(tmp_path, Scripted())
    try:
        repeated, _ = loop.context.request(actor, [])
        assert repeated == second
        path.unlink()
        reverted, definitions = loop.context.request(actor, [])
        assert reverted["instructions"] == first["instructions"]
        assert reverted["input"][: len(second["input"])] == second["input"]
        assert "variant" not in {d["name"] for d in definitions}
        assert "variant" not in reverted["input"][-1]["content"]
    finally:
        loop.store.close()


def test_native_schema_edits_fail_before_purchasing_instead_of_silently_rewriting_prefix(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        loop.context.request(actor, [])
        path = loop.agents.path(actor) / "tools/explain_self.py"
        path.write_text(path.read_text().replace('"""', '"""Changed native contract. ', 1))
        with pytest.raises(ValueError, match="Native explain_self schema changed"):
            loop.context.request(actor, [])
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()
