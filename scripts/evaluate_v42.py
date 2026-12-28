"""Bounded browser-free live revision/recall/continuity exercise; no market research."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import time

from bloom41.agents import Actor, PROFILES
from bloom41.loop import Loop
from bloom41.evaluation import Evaluation
from bloom41.models import Responses, final_text
from bloom41.recall import MemoryRecall
from bloom41.shadow import Cutovers
from bloom41.store import atomic, encoded
from bloom41.task_reviews import TaskReviews


ORIGIN = "fixture-release"
SOL = Actor("sol-continuity")
TASK_PATH = "memory/L1/release.md"
QUERY = "Why was the keyboard-only release allowed, and what screen-reader validation remains unverified?"


def report(loop):
    starts = loop.store.events("model.started")
    completed = {r["data"]["id"]: r for r in loop.store.events("model.completed")}
    failed = {r["data"]["id"]: r for r in loop.store.events("model.failed")}
    calls = []
    for start in starts:
        data = start["data"]
        end = completed.get(data["id"]) or failed.get(data["id"])
        seconds = None
        if end:
            seconds = (
                datetime.fromisoformat(end["at"]) - datetime.fromisoformat(start["at"])
            ).total_seconds()
        calls.append(
            {
                "id": data["id"],
                "scope": start["subject"],
                "profile": data.get("profile"),
                "purpose": data["purpose"],
                "status": end["kind"] if end else "unsettled",
                "seconds": seconds,
                "usage": end["data"].get("usage") if end else None,
                "uncertain": end["data"].get("uncertain", False) if end else True,
            }
        )
    messages = []
    for row in loop.store.events("message.prepared"):
        packet = row["data"]
        if packet["kind"] == "message" and packet["sender"] not in ("user", "system"):
            messages.append(
                {
                    "id": packet["id"],
                    "sender": packet["sender"],
                    "recipient": packet["recipient"],
                    "body": loop.store.read(packet["body"]).decode(),
                    "delivered": bool(loop.store.by_key("message-delivered:" + packet["id"])),
                }
            )
    branches = []
    for row in loop.store.events("branch.created"):
        data = row["data"]
        actor = Actor(data["owner"], row["subject"])
        first = next(
            (s for s in starts if s["subject"] == actor.scope and s["data"]["purpose"] == "agent"),
            None,
        )
        exact = None
        if first:
            parent = loop.store.json(data["seed"]["request"])
            child = loop.store.json(first["data"]["request"])
            exact = {
                "instructions": parent["instructions"] == child["instructions"],
                "tools": parent["tools"] == child["tools"],
                "input_prefix": parent["input"] == child["input"][: len(parent["input"])],
                "parent_input_items": len(parent["input"]),
            }
        branches.append(
            {
                "id": actor.scope,
                "checkpoint": data.get("checkpoint_turn"),
                "review": data.get("review_id"),
                "terra": data.get("terra", True),
                "retired": loop.agents.retired(actor),
                "exact_prefix": exact,
            }
        )
    return {
        "calls": calls,
        "branches": branches,
        "messages": messages,
        "task_rows": loop.store.task_rows(SOL.agent),
        "deliveries": loop.outbox.audit(),
        "status": loop.status(),
        "stages": [r["data"] for r in loop.store.events("evaluation.stage_completed")],
        "storage_bytes": sum(
            p.stat().st_size
            for p in loop.store.root.rglob("*")
            if p.is_file() and not p.is_symlink()
        ),
    }


async def exercise(args):
    exists = (args.root / "control/events").exists()
    if exists != args.resume:
        raise RuntimeError(
            "Use a fresh workspace, or explicitly --resume the inspected interrupted evaluation"
        )
    provider = Responses(args.provider, timeout=90, deadline=300)
    provider.headers()  # Validate existing login without displaying or persisting its contents.
    args.output.mkdir(parents=True, exist_ok=args.resume)
    if args.resume:
        archive = args.output / "attempts" / datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        archive.mkdir(parents=True)
        for file in args.output.iterdir():
            if file.is_file():
                shutil.copyfile(file, archive / file.name)
    loop = Loop(args.root, provider, heartbeat=0.1, trusted_tools=args.trusted_tools)
    evaluation = Evaluation(loop.models, args.calls)
    loop.agents.create(
        SOL.agent,
        "sol",
        "Own the synthetic release criteria and evidence assessment in a bounded continuity exercise",
        principal=Actor("astra"),
    )
    fixture = loop.agents.path(SOL) / "work/fixture-evidence.txt"
    if not args.resume:
        atomic(
            fixture,
            (
                "Synthetic fixture, not a real product test.\nK17: keyboard-only navigation PASS.\nS23: screen-reader labels NOT TESTED. No evidence establishes that requirement.\n"
                + "\n".join(
                    f"K17 step {n:03}: keyboard traversal advanced to expected focus; synthetic diagnostic row."
                    for n in range(1, 301)
                )
            ).encode(),
        )
    provenance = {
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "host": os.uname().nodename,
        "pid": os.getpid(),
        "started": datetime.now(timezone.utc).isoformat(),
        "models": PROFILES,
        "call_cap": args.calls,
        "workspace": str(args.root),
        "browser": False,
        "setup": "Host replays initial Astra/Sol setup; model-authored task/reviews run through normal scheduler. Recall reuse and cutover are explicit control phases.",
    }
    atomic(args.output / ("run-current.json" if args.resume else "run.json"), encoded(provenance))
    event_loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        event_loop.add_signal_handler(sig, setattr, loop, "stopping", True)

    def save():
        value = report(loop)
        atomic(args.output / "report.json", encoded(value))
        atomic(
            args.output / "messages.txt",
            "\n\n".join(
                f"{m['sender']} -> {m['recipient']}\n{m['body']}" for m in value["messages"]
            ).encode(),
        )

    def task():
        return next(
            (t for t in loop.store.task_rows(SOL.agent) if t.get("path") == TASK_PATH), None
        )

    def healthy():
        if loop.stopping:
            raise RuntimeError("Evaluation stopped by operator; receipts retained")
        if any(t["status"] == "blocked" for t in loop.turns()):
            raise RuntimeError(
                "A turn is blocked; inspect original receipts before deciding recovery"
            )
        if any(j["status"] not in ("completed", "cancelled") for j in loop.jobs.states()):
            raise RuntimeError("A tool did not complete cleanly; no test continuation was invented")

    async def stage(name, body):
        completed = loop.store.by_key("evaluation-completed:" + name)
        if completed:
            return completed["data"]
        began = time.monotonic()
        before = len(loop.store.events("model.started"))
        loop.store.event(
            "evaluation.stage_started", name, {"name": name}, key="evaluation-start:" + name
        )
        loop.messages.deliver(
            "astra",
            SOL.scope,
            body,
            message_id="fixture-" + name,
            metadata={"origin": ORIGIN, "urgent": True},
        )
        await evaluation.run(loop.run(seconds=args.stage_seconds))
        healthy()
        value = {
            "name": name,
            "seconds": time.monotonic() - began,
            "calls": len(loop.store.events("model.started")) - before,
            "task": task(),
        }
        loop.store.event(
            "evaluation.stage_completed", name, value, key="evaluation-completed:" + name
        )
        save()
        print(json.dumps({k: value[k] for k in ("name", "seconds", "calls")}), flush=True)
        return value

    failure = None
    try:
        if args.resume:
            if evaluation.remaining() == 0:
                raise RuntimeError(
                    "Evaluation ceiling reached; resume does not reset its purchase count"
                )
            await evaluation.run(loop.run(seconds=args.stage_seconds))
            healthy()
        loop.messages.deliver(
            "user",
            "astra",
            "This is a bounded browser-free harness exercise, not a real release. The driver has created sol-continuity and replays your initial assignments. Sol owns the fixture board and historical reviews. Give a brief user update when a substantive conclusion arrives; routine status can park empty. Do not research, create other agents, change criteria yourself or assign extra work. Later authorized fixture instructions will be supplied explicitly. No browser or shell work is needed.",
            message_id=ORIGIN,
            metadata={"urgent": True},
        )
        defined = await stage(
            "definition",
            f"Create {TASK_PATH} as a clear active task definition for a synthetic accessibility release. The original success criteria require BOTH keyboard-only navigation and screen-reader labels, each backed by test evidence. Record why both matter and the fact that validation is pending. Use edit_file to establish the definition/checkpoint, send Astra a short status, then park. Do not complete or start a review yet. This is planning only, not implementation; no browser/shell work or extra investigation forks.",
        )
        if not defined["task"] or defined["task"]["status"] != "active":
            raise AssertionError("Initial active task definition was not established")
        incomplete = await stage(
            "incomplete-evidence",
            f"Inspect work/fixture-evidence.txt using read_file. We are explicitly testing a completion proposal: call review_task for {TASK_PATH} with task_status='completed', an accurate proposed definition recording the evidence actually present, and that evidence file. The historical reviewer should assess sufficiency against the original task. Do not treat a successful tool receipt as agreement: read its substantive report and apply completion only if justified. Continue an independent brief status to Astra while waiting, then send your decision and park. Do not add synthetic test results or implement anything.",
        )
        if incomplete["task"]["status"] != "active" or not loop.store.events(
            "task.review_requested"
        ):
            raise AssertionError(
                "Incomplete-evidence review did not leave the original task active"
            )
        first_review = loop.store.events("task.review_requested")[0]["data"]
        if not TaskReviews(loop.store).reports(first_review, consumed=True):
            raise AssertionError("The owner has not consumed the incomplete-evidence assessment")
        await stage(
            "authorized-revision",
            f"New authoritative user requirement for this fixture: the immediate release is now keyboard-only. Screen-reader labels are explicitly deferred to a later release; S23 remains untested and must not be represented as passed. Preserve that follow-up/limitation in the task account. Request a historical review of a revised {TASK_PATH} proposal, with task_status='completed' for the narrowed initial release and the K17 evidence. If supported, apply the exact reviewed proposal yourself using its review_id. Send Astra the decision and what remains unverified. Keep the evidence and outstanding follow-up available for continuation; do not fabricate verification or research anything else. Then park.",
        )
        if task()["status"] != "completed":
            raise AssertionError("Authorized narrowing was not reviewed and applied")
        await loop.jobs.start()
        try:
            loop.models.recover()
            recall = MemoryRecall(loop.store)
            before = len(loop.store.events("model.started"))
            first = await evaluation.run(
                recall.scan(SOL, QUERY, loop.models, job_id="evaluation-recall-1", origin=ORIGIN)
            )
            middle = len(loop.store.events("model.started"))
            second = await evaluation.run(
                recall.scan(SOL, QUERY, loop.models, job_id="evaluation-recall-2", origin=ORIGIN)
            )
            after = len(loop.store.events("model.started"))
            atomic(
                args.output / "recall.json",
                encoded(
                    {
                        "first": first,
                        "second": second,
                        "first_calls": middle - before,
                        "repeat_calls": after - middle,
                    }
                ),
            )
            if (middle <= before and not args.resume) or after != middle:
                raise AssertionError(
                    "Recall did not demonstrate a first selection and zero-purchase repeat"
                )
            if not loop.store.events("context.shadow_promoted", SOL.scope):
                cutovers = Cutovers(loop.context, loop.models, threshold=40000)
                candidate = cutovers.prepare(SOL, force=True)
                if not candidate:
                    raise AssertionError("No context handover candidate was prepared")
                checked = await evaluation.run(cutovers.check(candidate))
                promoted = cutovers.promote(candidate)
                atomic(
                    args.output / "handover.json",
                    encoded({"plan": candidate, "check": checked, "promotion": promoted}),
                )
                if not promoted or promoted["kind"] != "context.shadow_promoted":
                    raise AssertionError(
                        "Live owner did not accept the context handover; old view retained"
                    )
        finally:
            await loop.jobs.close()
        await stage(
            "continuation",
            "Continue from the current working view: tell Astra exactly what allowed the initial fixture release, which test was actually evidenced, and which accessibility work remains unverified. Retrieve saved history if needed, but do not run new tests or change the task. Then park.",
        )
        if not loop.outbox.audit()["all_delivered"]:
            raise AssertionError("Some authored messages were not delivered")
    except BaseException as exc:
        failure = type(exc).__name__ + ": " + str(exc)
        raise
    finally:
        save()
        atomic(
            args.output / "outcome.json",
            encoded(
                {
                    "mechanical_checks_passed": failure is None,
                    "failure": failure,
                    "remaining_calls": evaluation.remaining(),
                    "finished": datetime.now(timezone.utc).isoformat(),
                    "semantic_review": "Inspect messages.txt and immutable reviewer/model responses; scripted checks alone do not prove judgment quality",
                }
            ),
        )
        loop.store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--provider", choices=("codex", "openai"), default="codex")
    parser.add_argument("--calls", type=int, default=40)
    parser.add_argument("--stage-seconds", type=float, default=600)
    parser.add_argument("--trusted-tools", action="store_true")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume an inspected evaluation without adding calls or replaying completed phases",
    )
    args = parser.parse_args()
    if args.calls < 1 or args.calls > 40:
        parser.error("This exercise supports a total allowance of 1–40 calls")
    asyncio.run(exercise(args))


if __name__ == "__main__":
    main()
