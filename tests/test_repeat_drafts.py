"""Repeated message preparations preserve every declared recipient and frozen payload."""

import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from test_board import drive
from test_loop import call, final
from test_models_context import Scripted


def body(text="The supported answer.", target="user"):
    return f"---\ntarget: {target}\nexplain_self: The supplied evidence supports this message.\n---\n{text}"


def sends(suffix, *, attachments=None, recipients=("user", "lead")):
    return [
        call("send_message", {"recipient": r, "attachments": attachments or {}}, r + suffix)
        for r in recipients
    ]


async def setup(root):
    loop = Loop(root, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin")
    await loop.jobs.start()
    loop.messages.deliver(
        "user", "astra", "Answer and share the result with the lead.", message_id="question"
    )
    await drive(
        loop,
        Actor("astra"),
        [call("create_agent", {"name": "lead", "responsibility": "Research lead"}, "create")],
    )
    return loop, Actor("astra")


@pytest.mark.parametrize("restart", [False, True])
async def test_repeated_fanout_after_note_repair_delivers_both_once(tmp_path, restart):
    loop, actor = await setup(tmp_path)
    try:
        await drive(loop, actor, sends("first"))
        await drive(loop, actor, [final("---\ntarget: user\n---\nThe supported answer.")])
        await drive(loop, actor, sends("retry"))
        assert len(loop.outbox.audit()["unused_preparations"]) == 4
        assert not loop.outbox.audit()["complete"]
        if restart:
            await loop.jobs.close()
            loop.store.close()
            loop = Loop(
                tmp_path, Scripted(), message_notes="astra", trusted_tools=sys.platform != "darwin"
            )
            await loop.jobs.start()
            loop.store.sync(rebuild=True)
        turn, _ = await drive(loop, actor, [final(body())])
        assert loop.turn(turn["id"])["message_routing"]["reason"] == "pending-send"
        for recipient in ("user", "lead"):
            packets = [
                p
                for p in loop.messages.pending(recipient)
                if loop.store.read(p["body"]).decode() == body()
            ]
            assert len(packets) == 1
            assert len(packets[0]["metadata"]["draft_jobs"]) == 2
        loop.dispatch(actor, loop.turn(turn["id"]))
        assert len(loop.messages.pending("user")) == 1
        audit = loop.outbox.audit()
        assert audit["complete"] and not audit["unused_preparations"]
        assert {p["status"] for p in audit["preparations"]} == {"delivered"}
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("changed", [False, True])
async def test_repeated_preparation_compares_actual_frozen_attachments(tmp_path, changed):
    loop, actor = await setup(tmp_path)
    try:
        path = loop.agents.path(actor) / "work/evidence.txt"
        path.write_text("Original evidence")
        args = {"files": ["work/evidence.txt"]}
        await drive(loop, actor, sends("first", attachments=args))
        if changed:
            path.write_text("Revised evidence")
        await drive(loop, actor, sends("retry", attachments=args))
        turn, _ = await drive(loop, actor, [final(body())])
        route = loop.turn(turn["id"])["message_routing"]
        if changed:
            assert route["reason"] == "ambiguous" and not loop.messages.pending("user")
            assert len(loop.outbox.audit()["unused_preparations"]) == 4
        else:
            assert route["recipients"] == ["lead", "user"]
            for recipient in route["recipients"]:
                packet = loop.messages.pending(recipient)[-1]
                assert any(
                    loop.store.read(a["source"]) == b"Original evidence"
                    for a in packet["attachments"]
                )
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_explicit_new_destination_settles_redirected_preparations_only_after_delivery(
    tmp_path,
):
    loop, actor = await setup(tmp_path)
    try:
        await drive(loop, actor, sends("first", recipients=("lead",)))
        turn, _ = await drive(loop, actor, [final(body(target="user"))])
        assert loop.turn(turn["id"])["message_routing"]["redirect_drafts"]
        audit = loop.outbox.audit()
        assert audit["complete"] and audit["preparations"][0]["status"] == "redirected"
        assert not loop.messages.pending("lead")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_new_user_task_does_not_reuse_or_silently_close_old_preparations(tmp_path):
    loop, actor = await setup(tmp_path)
    try:
        await drive(loop, actor, sends("old"))
        loop.messages.deliver(
            "user", actor.scope, "Now answer a different question.", message_id="new-question"
        )
        await drive(loop, actor, [final(body("The new answer."))])
        assert not loop.messages.pending("lead")
        assert len(loop.outbox.audit()["unused_preparations"]) == 2
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_user_delivery_does_not_drop_a_failed_peer_copy_or_repeat_the_user_send(tmp_path):
    loop, actor = await setup(tmp_path)
    original = loop.jobs.handlers["publish_message"]
    fail_peer = True

    async def publish(who, job, args):
        nonlocal fail_peer
        turn = loop.turn(job["turn"])
        if args["recipient"] == "lead" and loop.store.read(turn["final"]).strip() and fail_peer:
            fail_peer = False
            raise RuntimeError("Controlled peer publication failure")
        return await original(who, job, args)

    loop.jobs.handlers["publish_message"] = publish
    try:
        await drive(loop, actor, sends("first"))
        await drive(loop, actor, [final(body())], allow_failure=True)
        assert len(loop.messages.pending("user")) == 1
        assert not loop.messages.pending("lead")
        assert [p["recipient"] for p in loop.outbox.audit()["unused_preparations"]] == ["lead"]
        await drive(loop, actor, [final(body(target="lead"))])
        assert len(loop.messages.pending("user")) == len(loop.messages.pending("lead")) == 1
        assert loop.outbox.audit()["complete"]
    finally:
        await loop.jobs.close()
        loop.store.close()
