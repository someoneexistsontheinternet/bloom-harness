import hashlib
import sys

import pytest

from bloom41.agents import Actor
from bloom41.inbox import attention
from bloom41.loop import Loop
from test_delivery import done
from test_models_context import Scripted


@pytest.mark.parametrize("failure", ["ambiguous", "missing", "later-edit-invalid", "stale-hash"])
async def test_exact_replacements_fail_without_partial_writes(tmp_path, failure):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    path = loop.agents.path(actor) / "work/plan.md"
    original = b"alpha\r\nbeta\r\nbeta\r\n"
    path.write_bytes(original)
    args = {"path": "work/plan.md", "replacements": [{"old": "alpha", "new": "changed"}]}
    if failure == "ambiguous":
        args["replacements"] = [{"old": "beta", "new": "changed"}]
    elif failure == "missing":
        args["replacements"] = [{"old": "absent", "new": "changed"}]
    elif failure == "later-edit-invalid":
        args["replacements"].append({"old": "absent", "new": "changed"})
    else:
        args["expected_sha256"] = "0" * 64
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(actor, "edit_file", args)
        assert (await done(loop.jobs, job["id"]))["status"] == "failed"
        assert path.read_bytes() == original
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_quiet_plan_replacement_is_durable_without_review_but_failure_needs_attention(
    tmp_path,
):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    path = loop.agents.path(actor) / "work/plan.md"
    path.write_bytes("α pending\r\nKeep this line.\r\n".encode())
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            actor,
            "edit_file",
            {
                "path": "work/plan.md",
                "replacements": [{"old": "α pending", "new": "α checked"}],
                "notify": False,
            },
        )
        settled = await done(loop.jobs, job["id"])
        assert settled["status"] == "completed"
        assert path.read_bytes() == "α checked\r\nKeep this line.\r\n".encode()
        result = loop.store.json(settled["result"])
        assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        await loop.notify_jobs()
        (packet,) = loop.messages.pending(actor)
        assert not attention(packet)
        loop.inbox.prepare(actor)
        assert not loop.store.events("inbox.requested") and not loop.ready(actor)
        await loop.jobs.close()
        loop.store.close()
        loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
        loop.messages.deliver("user", "astra", "Continue with the result", message_id="next")
        assert {p["id"] for p in loop.ready(actor)} == {packet["id"], "next"}
        loop.messages.consume(loop.ready(actor), "fixture")
        await loop.jobs.start()
        bad = loop.jobs.submit(
            actor,
            "edit_file",
            {
                "path": "work/plan.md",
                "replacements": [{"old": "missing", "new": "x"}],
                "notify": False,
            },
        )
        assert (await done(loop.jobs, bad["id"]))["status"] == "failed"
        await loop.notify_jobs()
        result_packet = next(
            p for p in loop.messages.pending(actor) if p["metadata"].get("job") == bad["id"]
        )
        assert attention(result_packet)
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_patch_cannot_substitute_for_memory_approval(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    path = loop.agents.path(actor) / "memory/L0.md"
    original = path.read_bytes()
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            actor,
            "edit_file",
            {
                "path": "memory/L0.md",
                "replacements": [{"old": "anything", "new": "changed"}],
            },
        )
        result = await done(loop.jobs, job["id"])
        assert result["status"] == "failed" and path.read_bytes() == original
        assert not loop.store.events("memory.accepted")
    finally:
        await loop.jobs.close()
        loop.store.close()
