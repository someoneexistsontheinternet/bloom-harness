"""Review the actual final-field draft and publish its exact approved revision."""

import sys

import pytest

from bloom41.agents import Actor
from bloom41.answer_reviews import content
from bloom41.loop import Loop
from bloom41.store import uid
from test_board import drive
from test_loop import call, final
from test_models_context import Scripted


DRAFT = (
    "Option A costs less upfront. Option B is repairable. Warranty coverage remains uncertain.\n"
)


def message(target, body, *, extra=""):
    return (
        f"---\ntarget: {target}\n"
        "explain_self: Preserve the cost, repairability and warranty distinctions.\n"
        f"{extra}---\n{body}"
    )


async def step(loop, actor, output, **kwargs):
    if not loop.ready(actor):
        loop.messages.deliver(
            "system",
            actor.scope,
            "Continue the recorded test exchange.",
            message_id=uid("test-input"),
            kind="tool_result",
            metadata={"origin": "question", "urgent": True},
        )
    return await drive(loop, actor, output, **kwargs)


async def setup(root, *, policy="required", legacy=False):
    if legacy:
        from bloom41.store import Store

        store = Store(root)
        store.event("answer.policy", "workspace", {"policy": policy}, key="answer-review-policy")
        store.close()
    loop = Loop(
        root,
        Scripted(),
        answer_review=policy,
        message_notes="astra",
        trusted_tools=sys.platform != "darwin",
    )
    await loop.jobs.start()
    loop.messages.deliver(
        "user", "astra", "Compare purchase cost and long-term suitability.", message_id="question"
    )
    await step(
        loop,
        Actor("astra"),
        [
            call(
                "create_agent",
                {
                    "name": "lead",
                    "responsibility": "Investigate the comparison and retain qualifications",
                },
                "create",
            )
        ],
    )
    await step(loop, Actor("astra"), [final(message("lead", "Investigate the comparison."))])
    path = loop.agents.path(Actor("lead")) / "work/findings.md"
    path.write_text(
        "# Findings\n- Cost: A cheaper.\n- Repair: B repairable.\n- Warranty: uncertain.\n"
    )
    await step(
        loop,
        Actor("lead"),
        [
            final(
                message(
                    "astra",
                    "Cost and repairability are distinct.",
                    extra="findings: work/findings.md\n",
                )
            )
        ],
    )
    return loop


def findings(loop):
    return loop.store.reference(loop.answer_reviews.findings("question", "lead")["data"]["source"])


async def propose(loop, body=DRAFT):
    turn, _ = await step(
        loop,
        Actor("astra"),
        [
            final(
                message(
                    "lead",
                    body,
                    extra=f"findings: {findings(loop)}\nanswer_review: {{action: propose}}\n",
                )
            )
        ],
    )
    return "answer" + str(loop.answer_reviews.latest("question")["seq"]), turn


async def assess(loop, draft, action="agree", **kwargs):
    return await step(
        loop,
        Actor("lead"),
        [
            final(
                message(
                    "astra",
                    "The draft preserves the separate cost and repair implications and the uncertainty.",
                    extra=f"answer_review: {{action: {action}, draft: {draft}}}\n",
                )
            )
        ],
        **kwargs,
    )


async def publish(loop, draft, **kwargs):
    return await step(
        loop,
        Actor("astra"),
        [call("send_message", {"recipient": "user", "approved_answer": draft}, uid("publish"))],
        **kwargs,
    )


async def close(loop):
    await loop.jobs.close()
    loop.store.close()


@pytest.mark.parametrize("restart", [False, True])
async def test_exact_reviewed_answer_survives_restart_and_delivery_reentry(tmp_path, restart):
    loop = await setup(tmp_path)
    try:
        draft, authored = await propose(loop)
        await assess(loop, draft)
        if restart:
            await close(loop)
            loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
            loop.store.sync(rebuild=True)
            await loop.jobs.start()
        turn, jobs = await publish(loop, draft)
        packet = loop.messages.pending("user")[0]
        assert content(loop.store.read(packet["body"]).decode()) == DRAFT
        assert packet["metadata"]["authored_turn"] == authored["id"]
        assert packet["metadata"]["approved_answer"] == draft
        assert loop.store.read(loop.turn(turn["id"])["final"]) == b""
        assert not loop.answer_reviews.pending()
        job = next(j for j, _ in jobs if j["name"] == "send_message")
        receipt = next(r for r in loop.outbox.outcomes(Actor("astra")) if r["job"] == job["id"])
        assert receipt["status"] == "delivered"
        assert receipt["message"] == packet["id"]
        assert "| delivered |" in str(loop.outbox.updates(Actor("astra"), []))
        await loop.delivery.publish_answer(Actor("astra"), job, {"draft": draft})
        loop.messages.recover()
        assert len(loop.messages.pending("user")) == 1
        assert loop.outbox.audit()["complete"]
        assert len(loop.store.events("answer.published")) == 1
    finally:
        await close(loop)


async def test_legacy_approved_receipt_reconciles_without_resending(tmp_path, monkeypatch):
    from bloom41.outbox import Outbox

    intend = Outbox.intend

    def legacy_intent(self, actor, turn, job, recipient, **kwargs):
        return intend(self, actor, turn, job, recipient)

    monkeypatch.setattr(Outbox, "intend", legacy_intent)
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        await assess(loop, draft)
        _, jobs = await publish(loop, draft)
        job = next(j for j, _ in jobs if j["name"] == "send_message")
        loop.outbox.reject(job["id"], "Tool completed without a matching delivery receipt")
        rejected = loop.store.by_key("delivery-rejected:" + job["id"])
        await close(loop)
        loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
        loop.outbox.recover()
        receipt = next(r for r in loop.outbox.outcomes() if r["job"] == job["id"])
        assert receipt["status"] == "delivered"
        assert receipt["version"] > rejected["seq"]
        assert "delivered" in str(loop.outbox.updates(Actor("astra"), [], after=rejected["seq"]))
        assert loop.store.by_key(rejected["key"]) == rejected
        assert len(loop.messages.pending("user")) == 1
        assert len(loop.store.events("delivery.reconciled")) == 1
        loop.outbox.recover()
        assert len(loop.store.events("delivery.reconciled")) == 1
    finally:
        await close(loop)


@pytest.mark.parametrize(
    "failure", ["missing", "empty", "revise", "new_draft", "new_findings", "new_user"]
)
async def test_missing_or_stale_agreement_cannot_publish(tmp_path, failure):
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        if failure == "empty":
            await step(loop, Actor("lead"), [])
        elif failure == "revise":
            await assess(loop, draft, "revise")
        elif failure not in ("missing",):
            await assess(loop, draft)
        if failure == "new_draft":
            await propose(loop, DRAFT + "A new substantive claim.\n")
        elif failure == "new_findings":
            path = loop.agents.path(Actor("lead")) / "work/findings.md"
            path.write_text("A new warranty exclusion changes the comparison.\n")
            await step(
                loop,
                Actor("lead"),
                [
                    final(
                        message(
                            "astra",
                            "Warranty evidence changed.",
                            extra="findings: work/findings.md\n",
                        )
                    )
                ],
            )
        elif failure == "new_user":
            loop.messages.deliver(
                "user", "astra", "Now use different requirements.", message_id="new-task"
            )
        _, jobs = await publish(loop, draft, allow_failure=True)
        assert any(j["status"] == "failed" for j, _ in jobs)
        assert not loop.messages.pending("user")
    finally:
        await close(loop)


async def test_revision_exchange_replaces_the_candidate_not_the_approved_prose(tmp_path):
    loop = await setup(tmp_path)
    try:
        first, _ = await propose(loop, "Only purchase price matters.\n")
        await assess(loop, first, "revise")
        second, _ = await propose(loop)
        await assess(loop, second)
        await publish(loop, second)
        assert content(loop.store.read(loop.messages.pending("user")[0]["body"]).decode()) == DRAFT
        assert len(loop.store.events("answer.proposed")) == 2
    finally:
        await close(loop)


@pytest.mark.parametrize("policy", ["required", "off"])
async def test_final_guard_preserves_progress_and_legacy_policy(tmp_path, policy):
    loop = await setup(tmp_path, policy=policy)
    try:
        await step(loop, Actor("astra"), [final(message("user", "The comparison is underway."))])
        await step(
            loop,
            Actor("astra"),
            [final(message("user", DRAFT, extra="kind: answer\n"))],
            allow_failure=policy == "required",
        )
        answers = [p for p in loop.messages.pending("user") if p["metadata"].get("answer")]
        assert len(answers) == (0 if policy == "required" else 1)
        assert len(loop.messages.pending("user")) == (1 if policy == "required" else 2)
    finally:
        await close(loop)


async def test_empty_review_gets_one_reminder_never_implicit_agreement(tmp_path):
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        await step(loop, Actor("lead"), [])
        loop.recover_answer_reviews()
        checks = [p for p in loop.messages.pending("lead") if p["id"].startswith("answer_check_")]
        assert len(checks) == 1
        await step(loop, Actor("lead"), [])
        loop.recover_answer_reviews()
        assert not [p for p in loop.messages.pending("lead") if p["id"].startswith("answer_check_")]
        assert loop.status()["incomplete_answer_reviews"][0]["id"] == draft
        assert not loop.store.events("answer.assessed")
    finally:
        await close(loop)


async def test_wrong_actor_and_unconsumed_candidate_cannot_agree(tmp_path):
    loop = await setup(tmp_path)
    try:
        draft, _ = await propose(loop)
        data = loop.answer_reviews.draft(draft)
        turn = {"id": "forged", "origin": "question", "input_ids": []}
        text = message(
            "astra", "Agree.", extra=f"answer_review: {{action: agree, draft: {draft}}}\n"
        )
        with pytest.raises(PermissionError):
            loop.answer_reviews.prepare(
                Actor("astra"), turn, {"id": "x", "message": "m"}, "astra", text, []
            )
        with pytest.raises(ValueError, match="Consume"):
            loop.answer_reviews.prepare(
                Actor("lead"), turn, {"id": "y", "message": "n"}, "astra", text, []
            )
        assert not loop.answer_reviews.verdict(data)
    finally:
        await close(loop)


async def test_undelivered_agreement_and_unreceived_assessment_do_not_authorize(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        # A prepared assessment is not agreement received by either side.
        loop.store.event(
            "answer.assessed",
            "question",
            {
                "draft": ident,
                "action": "agree",
                "message": "never-delivered",
                "turn": "not-a-turn",
                "assessment": loop.store.put("Ready.", "text/plain"),
            },
            key="test-undelivered-verdict",
        )
        _, jobs = await publish(loop, ident, allow_failure=True)
        assert any(j["status"] == "failed" for j, _ in jobs)
        await assess(loop, ident)
        draft = loop.answer_reviews.draft(ident)
        fake = {
            "id": "not-consumed",
            "scope": "astra",
            "origin": "question",
            "input_ids": [],
            "final": loop.store.put("", "text/plain"),
        }
        with pytest.raises(ValueError, match="Consume the lead"):
            loop.answer_reviews.publication(Actor("astra"), fake, ident)
        assert loop.answer_reviews.verdict(draft)["data"]["action"] == "agree"
    finally:
        await close(loop)


async def test_frozen_answer_body_not_mutable_workfile_and_no_double_send_after_new_task(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        path = loop.agents.path(Actor("astra")) / "outbound/reviews" / (ident + ".md")
        path.write_text("Unreviewed replacement")
        await assess(loop, ident)
        await publish(loop, ident)
        packet = loop.messages.pending("user")[0]
        assert content(loop.store.read(packet["body"]).decode()) == DRAFT
        loop.messages.deliver("user", "astra", "Different task now.", message_id="next-task")
        _, jobs = await publish(loop, ident, allow_failure=True)
        assert any(j["status"] == "failed" for j, _ in jobs)
        assert len(loop.messages.pending("user")) == 1
    finally:
        await close(loop)


async def test_publish_rejects_rewritten_final_and_does_not_grant_sol_publication(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        _, jobs = await step(
            loop,
            Actor("astra"),
            [
                call("send_message", {"recipient": "user", "approved_answer": ident}, "rewrite"),
                final(message("user", "A changed claim.")),
            ],
            allow_failure=True,
        )
        assert any(j["status"] == "failed" for j, _ in jobs)
        assert not loop.messages.pending("user")
        _, jobs = await step(
            loop,
            Actor("lead"),
            [call("send_message", {"recipient": "user", "approved_answer": ident}, "wrong-author")],
            allow_failure=True,
        )
        assert any(j["status"] == "failed" for j, _ in jobs)
        assert not loop.messages.pending("user")
    finally:
        await close(loop)


async def test_new_shared_findings_cannot_be_approved_in_same_verdict(tmp_path):
    loop = await setup(tmp_path, legacy=True)
    try:
        ident, _ = await propose(loop)
        (loop.agents.path(Actor("lead")) / "work/findings.md").write_text("New material exclusion.")
        _, jobs = await step(
            loop,
            Actor("lead"),
            [
                final(
                    message(
                        "astra",
                        "Ready despite changes.",
                        extra=f"findings: work/findings.md\nanswer_review: {{action: agree, draft: {ident}}}\n",
                    )
                )
            ],
            allow_failure=True,
        )
        assert any(j["status"] == "failed" for j, _ in jobs)
        assert loop.answer_reviews.verdict(loop.answer_reviews.draft(ident)) is None
    finally:
        await close(loop)


async def test_prepared_publication_recovers_once_without_rejudging_accepted_effect(tmp_path):
    loop = await setup(tmp_path)
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        original = loop.messages.deliver

        def fail_after_intent(sender, recipient, text, **kwargs):
            result = original(sender, recipient, text, **kwargs)
            if kwargs.get("message_id") == "final_" + ident:
                raise RuntimeError("Lost delivery acknowledgement after durable effect")
            return result

        loop.delivery.messages.deliver = fail_after_intent
        await publish(loop, ident, allow_failure=True)
        assert len(loop.messages.pending("user")) == 1
        await close(loop)
        loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
        await loop.jobs.start()
        loop.messages.recover()
        assert len(loop.messages.pending("user")) == 1
        assert not loop.answer_reviews.pending()
        assert len(loop.store.events("answer.published")) == 1
    finally:
        await close(loop)


def test_cli_default_preserves_existing_workspace_policy(tmp_path):
    from bloom41.agents import Agents
    from bloom41.answer_reviews import AnswerReviews, configure
    from bloom41.store import Store

    store = Store(tmp_path)
    Agents(store).bootstrap()
    configure(store, "cli-default")
    assert not AnswerReviews(store).enabled()
    with pytest.raises(ValueError, match="fresh"):
        configure(store, "required")
    store.close()


async def test_profiler_links_candidate_assessment_and_exact_publication(tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from build_profiler_site import build
    from profile_run import Trace

    loop = await setup(tmp_path / "workspace")
    try:
        ident, _ = await propose(loop)
        await assess(loop, ident)
        await publish(loop, ident)
        data, _ = build(
            Trace(loop.store.root, tmp_path / "run").build(), tmp_path / "site", template="v42"
        )
        item = data["v42"]["answers"][0]
        assert item["id"] == ident and item["status"] == "Published"
        assert item["body_exact"] and item["published"]
        assert item["assessments"][0]["action"] == "agree"
        assert item["assessments"][0]["consumed"]
    finally:
        await close(loop)


async def test_findings_fanout_to_own_fork_is_ordinary_delivery(tmp_path):
    loop = await setup(tmp_path)
    try:
        await step(
            loop,
            Actor("lead"),
            [call("fork_self", {"question": "Check supporting evidence."}, "fork")],
        )
        branch = loop.store.events("branch.created")[-1]["subject"]
        path = loop.agents.path(Actor("lead")) / "work/findings.md"
        path.write_text("Cost, repair and the updated warranty qualification.\n")
        text = message(
            "astra", "Updated evidence for both of you.", extra="findings: work/findings.md\n"
        )
        await step(
            loop,
            Actor("lead"),
            [
                call("send_message", {"recipient": "astra"}, "to-astra"),
                call("send_message", {"recipient": branch}, "to-fork"),
                final(text),
            ],
        )
        current = loop.answer_reviews.findings("question", "lead")
        assert loop.store.read(current["data"]["source"]).decode() == path.read_text()
        assert any(
            loop.store.read(p["body"]).decode() == text for p in loop.messages.pending(branch)
        )
        path.write_text("Further private work for the fork, not yet shared with Astra.\n")
        await step(
            loop,
            Actor("lead"),
            [
                final(
                    message(branch, "Investigate this next.", extra="findings: work/findings.md\n")
                )
            ],
        )
        assert loop.answer_reviews.findings("question", "lead")["seq"] == current["seq"]
    finally:
        await close(loop)


async def test_user_change_during_candidate_inference_retains_old_boundary(tmp_path):
    loop = await setup(tmp_path)
    original = loop.models.provider.generate
    try:

        async def intervening(request):
            loop.messages.deliver(
                "user",
                "astra",
                "Change the original priorities.",
                message_id="changed-during-inference",
            )
            return await original(request)

        loop.models.provider.generate = intervening
        _, jobs = await step(
            loop,
            Actor("astra"),
            [
                final(
                    message(
                        "lead",
                        DRAFT,
                        extra=f"findings: {findings(loop)}\nanswer_review: {{action: propose}}\n",
                    )
                )
            ],
            allow_failure=True,
        )
        assert any("New user instructions" in (j.get("error") or "") for j, _ in jobs)
        assert not loop.store.events("answer.proposed")
        assert not loop.messages.pending("user")
    finally:
        await close(loop)
