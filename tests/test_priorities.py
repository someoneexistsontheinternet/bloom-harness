import json
import sys

import jsonschema
import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41 import priorities
from test_board import drive, setup, consultation
from test_loop import call, final
from test_models_context import Scripted


async def test_named_priorities_order_and_default_are_visible_and_validated(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        actor = Actor("astra")
        loop.messages.deliver(
            "user", actor.scope, "Investigate several questions", message_id="question"
        )
        await drive(
            loop,
            actor,
            [
                call(
                    "create_task",
                    {
                        "title": level,
                        "question": "Investigate " + level,
                        "priority": level,
                        "launch": False,
                    },
                    level,
                )
                for level in ("low", "normal", "high", "critical")
            ],
        )
        cards = sorted(loop.board.cards(actor.agent), key=priorities.order)
        assert [c["priority"] for c in cards] == list(priorities.LEVELS)
        assert all(c["priority_scale"] == priorities.SCALE for c in cards)
        text = loop.board.render(actor.agent)
        assert priorities.GUIDE in text and "Default: normal" in text
        await drive(
            loop,
            actor,
            [
                call(
                    "create_task",
                    {
                        "title": "default",
                        "question": "A supporting check",
                        "launch": False,
                    },
                    "default",
                )
            ],
        )
        assert loop.board.cards(actor.agent)[-1]["priority"] == "normal"
        for invalid in (2, "P2", "urgent", "HIGH"):
            with pytest.raises(jsonschema.ValidationError):
                loop.jobs.submit(
                    actor,
                    "create_task",
                    {
                        "title": "invalid",
                        "question": "invalid",
                        "priority": invalid,
                    },
                )
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_legacy_default_survives_and_adoption_appends_catalog_without_relabeling_history(
    tmp_path,
):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        actor = Actor("astra")
        path = loop.agents.path(actor) / "tools/create_task.py"
        current = path.read_bytes()
        path.write_text('''NOTIFY_ON_SUCCESS = False
async def run(tool, title: str, question: str, expectations: str = "", priority: int = 0, parents: list[str] | None = None, launch: bool = True):
    """Legacy numeric priorities: larger scores first."""
    return await tool.request("board", title=title, question=question, expectations=expectations, priority=priority, parents=parents, launch=launch)
''')
        loop.messages.deliver("user", actor.scope, "Preserve old work", message_id="question")
        before, _ = await drive(
            loop,
            actor,
            [
                call(
                    "create_task",
                    {
                        "title": "legacy",
                        "question": "Old question",
                        "launch": False,
                    },
                    "legacy",
                )
            ],
        )
        old = loop.board.cards(actor.agent)[0]
        assert old["priority"] == 0 and old["priority_scale"] == priorities.LEGACY
        old_event = loop.store.latest("board.task", old["id"])
        path.write_bytes(current)
        after, _ = await drive(
            loop,
            actor,
            [
                call(
                    "create_task",
                    {
                        "title": "named",
                        "question": "New question",
                        "priority": "high",
                        "launch": False,
                    },
                    "named",
                )
            ],
        )
        a, b = (loop.store.json(t["request"]) for t in (before, after))
        assert a["instructions"] == b["instructions"] and a["tools"] == b["tools"]
        assert b["input"][: len(a["input"])] == a["input"]
        assert "Use these names, never numeric scores" in json.dumps(b["input"])
        assert "legacy score 0" in loop.board.render(actor.agent)
        await drive(
            loop,
            actor,
            [
                call(
                    "update_task",
                    {
                        "task_id": old["id"],
                        "operation": "prioritize",
                        "priority": "normal",
                        "reason": "Explicitly assign the new meaning after reviewing the old task",
                    },
                    "adopt",
                )
            ],
        )
        updated = loop.board.cards(actor.agent)[0]
        assert updated["priority"] == "normal" and updated["priority_scale"] == priorities.SCALE
        assert loop.store.by_key(old_event["key"])["data"]["priority"] == 0
        rendered = loop.board.render(actor.agent)
        loop.store.sync(rebuild=True)
        assert loop.board.render(actor.agent) == rendered
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("legacy", [False, True])
async def test_followups_use_declared_priority_contract_and_preserve_legacy(tmp_path, legacy):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    try:
        owner, card, _ = await setup(loop)
        worker = Actor(owner.agent, card["worker"])
        _, _, reviewer = await consultation(loop, worker, card)
        await drive(loop, reviewer, [final("A is supported; B is still an open lead.")])
        path = loop.agents.path(worker) / "tools/submit_task.py"
        if legacy:
            path.write_text(path.read_text().replace("NAMED_PRIORITIES = True\n", ""))
        numeric = {"task_id": card["id"], "followups": [{"question": "Test B", "priority": 2}]}
        _, results = await drive(
            loop, worker, [call("submit_task", numeric, "numeric")], allow_failure=not legacy
        )
        job, result = next((j, v) for j, v in results if j["name"] == "submit_task")
        if legacy:
            assert result["status"] == "needs_final_message"
            await drive(loop, worker, [final("A holds; B remains open.")])
            submission = loop.board.cards(owner.agent)[0]["submission"]
            assert submission["followups"][0]["priority"] == 2
            assert submission["followup_priority_scale"] == priorities.LEGACY
        else:
            assert job["status"] == "failed" and "named task priority" in job["error"]
            assert not loop.store.events("board.submission_pending")
            args = {"task_id": card["id"], "followups": [{"question": "Test B"}]}
            await drive(loop, worker, [call("submit_task", args, "named")])
            await drive(loop, worker, [final("A holds; B remains open.")])
            submission = loop.board.cards(owner.agent)[0]["submission"]
            assert submission["followups"][0]["priority"] == "normal"
            assert submission["followup_priority_scale"] == priorities.SCALE
    finally:
        await loop.jobs.close()
        loop.store.close()
