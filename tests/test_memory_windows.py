import json

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory_files import MemoryFiles
from bloom41.memory_views import MemoryViews
from test_memory_files import edit
from test_memory_views import retain, updates
from test_models_context import Scripted


def task(loop, n, *, active=False):
    ident = "question" + str(n)
    loop.messages.deliver("user", "astra", "Literal user question " + str(n), message_id=ident)
    loop.store.event(
        "turn.state",
        "definition" + str(n),
        {"id": "definition" + str(n), "scope": "astra", "origin": ident, "status": "completed"},
        key="definition" + str(n),
    )
    edit(
        MemoryFiles(loop.store),
        "task" + str(n),
        {
            "path": "memory/L1/" + ident + ".md",
            "text": f"# Task {n}\nPreserve the exact obligation {n}.",
        },
        turn="definition" + str(n),
    )
    loop.messages.consume([loop.package(ident)], "definition" + str(n))
    loop.messages.deliver(
        "astra",
        "user",
        "Literal answer " + str(n),
        message_id="answer" + str(n),
        metadata={"origin": ident, "answer": True},
    )
    if not active:
        loop.store.event(
            "task.indexed", ident, {"owner": "astra", "status": "completed"}, key="closed" + str(n)
        )


def test_recent_window_keeps_verbatim_exchanges_and_older_active_work_without_pending_echo(
    tmp_path,
):
    loop = Loop(tmp_path, Scripted())
    try:
        for n in range(7):
            task(loop, n, active=n == 0)
        window = json.dumps(loop.context.recent_window(Actor("astra"), tasks=2))
        for n in (0, 5, 6):
            assert window.count("Literal user question " + str(n)) == 1
            assert window.count("Literal answer " + str(n)) == 1
            assert "exact obligation " + str(n) in window
        assert "Literal user question 1" not in window
        loop.messages.deliver("user", "astra", "A fresh pending instruction", message_id="pending")
        request, _ = loop.context.request(Actor("astra"), [loop.package("pending")])
        assert json.dumps(request).count("A fresh pending instruction") == 1
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_markdown_index_full_profile_reboot_and_updates_are_real_exposure(tmp_path):
    loop = Loop(tmp_path, Scripted())
    actor, memory = Actor("astra"), MemoryFiles(loop.store)
    try:
        edit(
            memory,
            "entity",
            {
                "path": "memory/entities/user.md",
                "text": "# User\nExact private preference: thorough evidence.",
            },
        )
        first = edit(
            memory,
            "lesson",
            {
                "path": "memory/L2/lessons/receipts.md",
                "text": "# Check delivery outcomes\nScope: asynchronous work\nOriginal detailed lesson.",
            },
        )
        initial, _ = loop.context.request(actor, [])
        assert '"private":' not in initial["input"][0]["content"]
        assert "Check delivery outcomes" in initial["input"][0]["content"]
        assert "Scope: asynchronous work" in initial["input"][0]["content"]
        assert "Exact private preference" not in initial["input"][0]["content"]
        assert "Exact private preference" in json.dumps(loop.context.reboot_prefix(actor))
        text = "# Check delivery outcomes\nScope: asynchronous work\nA corrected, consequential qualification."
        edit(
            memory,
            "lesson2",
            {
                "path": "memory/L2/lessons/receipts.md",
                "text": text,
                "expected_sha256": first["sha256"],
            },
        )
        next_request, _ = loop.context.request(actor, [])
        assert any(text in item for item in updates(next_request))
        retain(loop, actor, next_request, "seen-update")
        repeated, _ = loop.context.request(actor, [])
        assert json.dumps(repeated).count("A corrected, consequential qualification.") == 1
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


def test_a_catalog_timeline_uses_the_pinned_definition_revision(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        task(loop, 0, active=True)
        old = loop.store.task_rows("astra")[0]
        memory = MemoryFiles(loop.store)
        source = memory.accepted("astra")[old["path"]]["data"]["source"]
        edit(
            memory,
            "new-definition",
            {
                "path": old["path"],
                "text": "# New definition\nA different obligation.",
                "expected_sha256": source["sha256"],
            },
            turn="definition0",
        )
        rendered = MemoryViews(loop.store).render_task("astra", old)
        assert "exact obligation 0" in rendered and "different obligation" not in rendered
    finally:
        loop.store.close()
