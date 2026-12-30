"""Names are presentation; native history, routing and authority stay stable."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from bloom41.agents import Actor, Agents, resource_directory
from bloom41.context import Context
from bloom41.loop import Loop
from bloom41.names import DEFAULTS, Names, configure, parse, set_names
from bloom41.store import Store
from test_answer_reviews import assess, close, propose, publish, setup, step
from test_loop import call, final
from test_models_context import Scripted

CUSTOM = {"astra": "Iris", "sol": "Rowan", "terra": "Moss", "luna": "Wren"}


def seed_names(root):
    store = Store(root)
    configure(store, CUSTOM)
    store.close()


def notices(request):
    return [
        item["content"]
        for item in request["input"]
        if item.get("role") == "developer"
        and isinstance(item.get("content"), str)
        and item["content"].startswith("Current role names (")
    ]


def test_templates_are_explicit_and_do_not_interpolate_other_braces(tmp_path):
    store = Store(tmp_path)
    try:
        configure(store, CUSTOM)
        assert (
            Names(store).render('{{names.astra}} {"target": "astra"} {{unrelated}}')
            == 'Iris {"target": "astra"} {{unrelated}}'
        )
        with pytest.raises(ValueError, match="Unknown role-name"):
            Names(store).render("{{names.missing}}")
        for role in ("astra", "sol", "terra"):
            text = Names(store).render(
                (resource_directory("profiles") / (role + ".md")).read_text()
            )
            assert CUSTOM[role] in text and "{{names." not in text
        assert not store.events("model.started")
    finally:
        store.close()


@pytest.mark.parametrize(
    "values",
    [
        {"unknown": "Name"},
        {"astra": ""},
        {"astra": "Two\nlines"},
        {"astra": " Name"},
        {"astra": "{{names.sol}}"},
        {"astra": "Sol"},
    ],
)
def test_invalid_names_do_not_mutate_configuration(tmp_path, values):
    store = Store(tmp_path)
    try:
        configure(store)
        original = Names(store).row()
        with pytest.raises(ValueError):
            set_names(store, values)
        assert Names(store).row() == original
        assert Names(store).values() == DEFAULTS
    finally:
        store.close()


async def test_configured_names_reach_real_turns_and_keep_permissions_and_routing(tmp_path):
    seed_names(tmp_path)
    loop = await setup(tmp_path)
    try:
        for actor, expected in ((Actor("astra"), "Iris"), (Actor("lead"), "Rowan")):
            request = loop.store.json(loop.turns(actor)[-1]["request"])
            assert expected in request["instructions"]
            assert "{{names." not in request["instructions"]
            assert len(notices(request)) == 1
            assert all(label in notices(request)[0] for label in CUSTOM.values())
        with pytest.raises(PermissionError, match="coordinator"):
            loop.agents.create(
                "unauthorized", "sol", "Attempted authority change", principal=Actor("lead")
            )
        assert loop.messages.resolve("astra") == Actor("astra")
        with pytest.raises(ValueError, match="Unknown agent"):
            loop.messages.resolve("Iris")
        with pytest.raises(RuntimeError, match="Stop the workspace runner"):
            set_names(loop.store, {"astra": "Aurora"})
        draft, _ = await propose(loop)
        await assess(loop, draft)
        await publish(loop, draft)
        assert loop.messages.pending("user")[0]["metadata"]["approved_answer"] == draft
        assert loop.outbox.audit()["complete"]
    finally:
        await close(loop)


async def test_rename_appends_without_changing_native_prefix_or_fork_seed(tmp_path):
    seed_names(tmp_path)
    loop = await setup(tmp_path)
    try:
        parent, _ = await step(
            loop,
            Actor("lead"),
            [call("fork_self", {"question": "Check the saved comparison."}, "fork")],
        )
        original = loop.store.json(parent["request"])
        original_bytes = loop.store.read(parent["request"])
        branch_row = loop.store.events("branch.created")[-1]
        branch = Actor("lead", branch_row["subject"])
        await loop.jobs.close()
        set_names(loop.store, {"astra": "Aurora", "sol": "Cedar"})
        await loop.jobs.start()
        turn, _ = await step(loop, branch, [])
        inherited = loop.store.json(turn["request"])
        assert inherited["instructions"] == original["instructions"]
        assert inherited["tools"] == original["tools"]
        assert inherited["input"][: len(original["input"])] == original["input"]
        assert "Aurora" in notices(inherited)[-1] and "Cedar" in notices(inherited)[-1]
        assert (
            "lead/parent routing address: lead" in loop.context.identity_prefix(branch)["content"]
        )
        turn, _ = await step(loop, Actor("lead"), [])
        updated = loop.store.json(turn["request"])
        assert updated["instructions"] == original["instructions"]
        assert updated["tools"] == original["tools"]
        assert updated["input"][: len(original["input"])] == original["input"]
        assert loop.store.read(parent["request"]) == original_bytes
        current_notice = notices(updated)[-1]
        await close(loop)
        loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
        loop.store.sync(rebuild=True)
        await loop.jobs.start()
        await step(loop, Actor("lead"), [])
        restarted = loop.store.json(loop.turns(Actor("lead"))[-1]["request"])
        assert restarted["instructions"] == original["instructions"]
        assert notices(restarted).count(current_notice) == 1
        assert loop.store.read(parent["request"]) == original_bytes
    finally:
        await close(loop)


async def test_name_update_survives_answer_continuation_and_next_user_task(tmp_path):
    seed_names(tmp_path)
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        await assess(loop, draft)
        await publish(loop, draft)
        loop.answer_reviews.follow_through()
        before = loop.store.json(loop.turns(Actor("astra"))[-1]["request"])
        await loop.jobs.close()
        set_names(loop.store, {"astra": "Aurora"})
        await loop.jobs.start()
        await step(loop, Actor("astra"), [])
        continued = loop.store.json(loop.turns(Actor("astra"))[-1]["request"])
        assert "Aurora" in notices(continued)[-1]
        assert continued["instructions"] == before["instructions"]
        text = "New question: preserve literal {{names.astra}} in this quoted text."
        loop.messages.deliver("user", "astra", text, message_id="next-question")
        await step(loop, Actor("astra"), [])
        next_request = loop.store.json(loop.turns(Actor("astra"))[-1]["request"])
        assert "Aurora" in notices(next_request)[-1]
        assert next_request["instructions"] == before["instructions"]
        assert text in json.dumps(next_request["input"])
    finally:
        await close(loop)


def test_legacy_workspace_keeps_frozen_instructions_and_prepared_objects(tmp_path, monkeypatch):
    store = Store(tmp_path)
    try:
        with monkeypatch.context() as patch:
            patch.setattr("bloom41.names.configure", lambda *args, **kwargs: None)
            Agents(store).bootstrap()
        path = Agents(store).path("astra") / "instructions.md"
        path.write_text("Legacy instructions for Astra. Keep exact quoted names.")
        context = Context(store)
        original, _ = context.request(Actor("astra"), [])
        ref = store.put_payload(original)
        store.event(
            "turn.state",
            "pending",
            {"id": "pending", "scope": "astra", "status": "prepared", "request": ref},
            key="pending-turn",
        )
        configure(store)
        assert Names(store).row() is None
        assert not Names(store).updates(original["input"])
        set_names(store, CUSTOM)
        updated, _ = context.request(Actor("astra"), [])
        assert updated["instructions"] == original["instructions"]
        assert store.json(ref) == original
        assert path.read_text() == "Legacy instructions for Astra. Keep exact quoted names."
        assert "Iris" in notices(updated)[-1]
        assert store.current("turn.state")[0]["request"] == ref
        assert not store.events("model.started")
    finally:
        store.close()


def test_current_name_follows_accepted_contract_updates_without_prefix_rewrites(
    tmp_path, monkeypatch
):
    from bloom41.tool_sync import sync_tools
    from test_tool_sync import legacy

    seed_names(tmp_path)
    loop = Loop(tmp_path, Scripted())
    actor = Actor("astra")
    try:
        legacy(loop, monkeypatch)
        original, _ = loop.context.request(actor, [])
        sync_tools(loop.store, "astra", update_instructions=True)
        # The accepted contract contains Iris, but the next request must obey
        # the subsequent operator setting without rewriting either native prefix.
        set_names(loop.store, {"astra": "Aurora"})
        updated, _ = loop.context.request(actor, [])
        assert updated["instructions"] == original["instructions"]
        assert updated["tools"] == original["tools"]
        assert updated["input"][: len(original["input"])] == original["input"]
        tail = updated["input"][len(original["input"]) :]
        role_index = next(
            i
            for i, item in enumerate(tail)
            if item.get("content", "").startswith("Updated role instructions")
        )
        name_index = next(
            i
            for i, item in enumerate(tail)
            if item.get("content", "").startswith("Current role names")
        )
        assert "Iris" in tail[role_index]["content"]
        assert "Aurora" in tail[name_index]["content"] and name_index > role_index
        loop.context.append(actor, tail, key="adopted-contract-and-name")
        again, _ = loop.context.request(actor, [])
        assert again == updated
    finally:
        loop.store.close()


def test_cli_init_show_and_rename_are_persistent_without_inference(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root / "src") + os.pathsep + str(root / "lib")}

    def cli(*args):
        result = subprocess.run(
            [sys.executable, "-m", "bloom41.cli", "--root", str(tmp_path), *args],
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert (
        cli("init", "--name", "astra=Iris", "--name", "sol=Rowan")["role_names"]["astra"] == "Iris"
    )
    assert cli("names")["sol"] == "Rowan"
    assert cli("names", "--set", "astra=Aurora")["astra"] == "Aurora"
    assert cli("names")["astra"] == "Aurora"
    store = Store(tmp_path)
    assert len(store.events("persona.names")) == 2
    assert not store.events("model.started")
    store.close()
    with pytest.raises(ValueError):
        parse(["astra=Iris", "astra=Other"])


async def test_profiler_uses_recorded_names_and_leaves_receipts_exact(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from build_profiler_site import build
    from profile_run import Trace

    seed_names(tmp_path / "workspace")
    loop = await setup(tmp_path / "workspace")
    try:
        data, _ = build(
            Trace(loop.store.root, tmp_path / "run").build(), tmp_path / "site", template="v42"
        )
        labels = {lane["id"]: lane["label"] for lane in data["lanes"]}
        assert labels["astra"] == "Iris"
        assert labels["lead"].startswith("Rowan")
        assert labels["luna"] == "Wren / readers"
        assert labels["terra-astra"] == "Moss · Iris"
        assert {c["persona"] for c in data["v42"]["calls"]} <= set(CUSTOM.values())
        assert any(c["persona"] == "Iris" and c["profile"] == "astra" for c in data["v42"]["calls"])
        assert loop.agents.get(Actor("astra"))["id"] == "astra"
    finally:
        await close(loop)
