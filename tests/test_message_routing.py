"""Missing-body replies retain actual send intent, not the parent's default address."""

import sys

import pytest

from bloom41.agents import Actor
from bloom41.inbox import bypass
from bloom41.loop import Loop
from test_answer_copy import dispatch, setup
from test_delivery import done
from test_executable_explain import batch, entry
from test_loop import final
from test_models_context import Scripted


def leaves(loop):
    owner = Actor("lead")
    request, tools = loop.context.request(owner, [])
    seed = {"request": loop.store.put(request), "tools": tools}
    return [loop.agents.fork(owner, f"branch-{n}", seed, f"Investigate part {n}") for n in (1, 2)]


async def prepare(loop, actor, ident, recipients, *, attachments=None, origin="question"):
    dispatch(
        loop,
        actor,
        ident,
        [
            batch(
                *[
                    entry(
                        "send_message",
                        recipient=r,
                        **({"attachments": attachments} if attachments else {}),
                    )
                    for r in recipients
                ]
            )
        ],
        origin=origin,
    )
    for job in [j for j in loop.jobs.states() if j["turn"] == ident]:
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
    await loop.notify_jobs()
    return [
        p
        for p in loop.messages.pending(actor)
        if p["sender"] == "tool:send_message"
        and loop.jobs.get(p["metadata"]["job"])["turn"] == ident
    ]


async def deliver(loop, actor, ident, body, notices, *, origin="question"):
    turn = dispatch(
        loop,
        actor,
        ident,
        [final(body)] if body else [],
        inputs=[p["id"] for p in notices],
        origin=origin,
    )
    sends = [j for j in loop.jobs.states() if j["turn"] == ident]
    for job in sends:
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
    return turn, sends


@pytest.mark.parametrize("count", [1, 2])
@pytest.mark.parametrize("restart", [False, True])
async def test_unaddressed_sol_repair_targets_forks_and_replays_once(tmp_path, count, restart):
    loop = setup(tmp_path)
    recipients = [a.scope for a in leaves(loop)[:count]]
    await loop.jobs.start()
    notices = await prepare(loop, Actor("lead"), "prepare", recipients)
    if restart:
        await loop.jobs.close()
        loop.store.close()
        loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
        await loop.jobs.start()
    try:
        body = "Astra confirmed the premise. Please orient your assigned strand to it."
        turn, sends = await deliver(loop, Actor("lead"), "repair", body, notices)
        assert {j["arguments"]["recipient"] for j in sends} == set(recipients)
        assert not loop.messages.pending("astra")
        for recipient in recipients:
            (packet,) = loop.messages.pending(recipient)
            assert loop.store.read(packet["body"]).decode() == body
            assert packet["sender"] == packet["reply_to"] == "lead"
        assert all(loop.store.by_key("draft-used:" + p["metadata"]["job"]) for p in notices)
        loop.dispatch(Actor("lead"), turn)
        assert all(len(loop.messages.pending(r)) == 1 for r in recipients)
        assert not loop.store.events("model.started")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_split_notices_repair_only_the_received_destination(tmp_path):
    loop = setup(tmp_path)
    recipients = [a.scope for a in leaves(loop)]
    await loop.jobs.start()
    try:
        notices = await prepare(loop, Actor("lead"), "prepare", recipients)
        for n, notice in enumerate(notices):
            recipient = loop.jobs.get(notice["metadata"]["job"])["arguments"]["recipient"]
            _, sends = await deliver(loop, Actor("lead"), f"repair-{n}", f"Update {n}", [notice])
            assert [j["arguments"]["recipient"] for j in sends] == [recipient]
            assert (
                loop.store.read(loop.messages.pending(recipient)[0]["body"]).decode()
                == f"Update {n}"
            )
        assert not loop.messages.pending("astra")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_attachment_revision_follows_repaired_destination_not_another_question(tmp_path):
    loop = setup(tmp_path)
    (fork, _) = leaves(loop)
    actor = Actor("lead")
    evidence = loop.agents.path(actor) / "work/evidence.txt"
    evidence.write_text("Original evidence")
    await loop.jobs.start()
    try:
        notices = await prepare(
            loop, actor, "prepare", [fork.scope], attachments={"files": ["evidence.txt"]}
        )
        evidence.write_text("Later revision")
        await deliver(
            loop,
            actor,
            "other-question",
            f"---\ntarget: {fork.scope}\n---\nUnrelated question.",
            [],
            origin="another-question",
        )
        unrelated = loop.messages.pending(fork)[0]
        assert not unrelated["metadata"].get("draft_jobs")
        assert not any(
            loop.store.read(a["source"]) == b"Original evidence" for a in unrelated["attachments"]
        )
        _, sends = await deliver(loop, actor, "repair", "Here is the selected evidence.", notices)
        assert [j["arguments"]["recipient"] for j in sends] == [fork.scope]
        packet = loop.messages.pending(fork)[-1]
        assert any(
            loop.store.read(a["source"]) == b"Original evidence" for a in packet["attachments"]
        )
        assert packet["metadata"]["draft_jobs"] == [notices[0]["metadata"]["job"]]
    finally:
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize("mode", ["multiple-batches", "wrong-origin", "wrong-actor"])
async def test_ambiguous_repair_requires_an_address_instead_of_parent_fallback(tmp_path, mode):
    loop = setup(tmp_path)
    recipients = [a.scope for a in leaves(loop)]
    actor = Actor("lead")
    await loop.jobs.start()
    try:
        notices = await prepare(loop, actor, "prepare", recipients[:1])
        if mode == "multiple-batches":
            notices += await prepare(loop, actor, "prepare-next", recipients[1:])
        elif mode == "wrong-origin":
            actor_origin = "different-question"
        else:
            foreign = await prepare(loop, Actor("astra"), "foreign", ["lead"])
            notices = [
                loop.messages.deliver(
                    "tool:send_message",
                    "lead",
                    "Misassociated repair notice",
                    message_id="bad-notice",
                    kind="tool_result",
                    metadata=foreign[0]["metadata"],
                )
            ]
        origin = actor_origin if mode == "wrong-origin" else "question"
        turn, sends = await deliver(
            loop, actor, "ambiguous", "An unaddressed reply", notices, origin=origin
        )
        assert not sends and turn["message_routing"]["reason"] == "ambiguous"
        assert not [p for p in loop.messages.pending("astra") if p["sender"] == "lead"]
        repair = next(
            p for p in loop.messages.pending(actor) if p["id"].startswith("routing_repair_")
        )
        assert bypass(repair)
        _, sends = await deliver(
            loop,
            actor,
            "resolved",
            "---\ntarget: astra\n---\nExplicitly redirected.",
            [repair],
            origin=origin,
        )
        assert [j["arguments"]["recipient"] for j in sends] == ["astra"]
        assert len([p for p in loop.messages.pending("astra") if p["sender"] == "lead"]) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_empty_repair_parks_without_sending_or_manufacturing_another_wakeup(tmp_path):
    loop = setup(tmp_path)
    await loop.jobs.start()
    try:
        notices = await prepare(loop, Actor("lead"), "prepare", ["astra"])
        turn, sends = await deliver(loop, Actor("lead"), "park", "", notices)
        assert turn["idle"] and not sends and not loop.messages.pending("astra")
        assert not loop.messages.pending("lead")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_reply_address_is_always_the_actual_sender_including_forks(tmp_path):
    loop = setup(tmp_path)
    (fork, _) = leaves(loop)
    await loop.jobs.start()
    try:
        await deliver(loop, fork, "fork-report", "---\ntarget: lead\n---\nFinding.", [])
        assert loop.messages.pending("lead")[0]["reply_to"] == fork.scope
        await deliver(loop, Actor("astra"), "instruction", "---\ntarget: lead\n---\nFollow up.", [])
        assert loop.messages.pending("lead")[-1]["reply_to"] == "astra"
    finally:
        await loop.jobs.close()
        loop.store.close()
