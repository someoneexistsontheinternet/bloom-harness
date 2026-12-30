"""Twelve paid requests: unkeyed versus stable-affinity parent/fork continuations.

Uses real configured Sol requests and durable purchase receipts. No tools execute,
no browser starts, and unknown/failed purchases are never retried automatically.
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import os
import subprocess
import sys
import time

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.evaluation import Evaluation
from bloom41.models import Models, Responses, final_text
from bloom41.store import encoded
from bloom41.tokens import count


async def run(root, out):
    if (root / "control/events").exists():
        raise ValueError("Use a new workspace; a recorded probe must never be rerun implicitly")
    out.mkdir(parents=True, exist_ok=True)
    providers = {
        name: Responses(cache_affinity=name == "affinity", deadline=60)
        for name in ("control", "affinity")
    }
    loop = Loop(root, providers["affinity"])
    models = {name: Models(loop.store, provider) for name, provider in providers.items()}
    evaluation = Evaluation(loop.models, 12)
    for client in models.values():
        evaluation.attach(client)
    report = {
        "started": datetime.now(timezone.utc).isoformat(),
        "pid": os.getpid(),
        "process_start": subprocess.check_output(
            ["ps", "-p", str(os.getpid()), "-o", "lstart="], text=True
        ).strip(),
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "interpreter": sys.executable,
        "workspace": str(root),
        "limit": 12,
        "control": "Pooled HTTP, no explicit cache key or session/thread headers",
        "affinity": "Same pooled HTTP, durable owner-family cache key/session and separate thread IDs",
        "cases": [],
        "status": "running",
    }

    def save():
        (out / "report.json").write_text(json.dumps(report, indent=2))

    async def call(name, actor, stage, request, input_start, definitions):
        ident = actor.scope + "-" + stage
        ref = loop.store.put_payload(request)
        started = time.monotonic()
        response = await evaluation.run(
            models[name].call(
                actor,
                request,
                call_id=ident,
                purpose="cache_probe",
                profile="sol",
                origin="cache-probe",
            )
        )
        seconds = time.monotonic() - started
        if any(i.get("type") == "function_call" for i in response.get("output", [])):
            raise AssertionError("Probe requested an action; none was executed")
        loop.context.append(
            actor,
            request["input"][input_start:] + response["output"],
            key="turn-history:" + ident,
        )
        # This driver records an actual completed inference boundary, not a scripted response.
        loop.store.event(
            "turn.state",
            ident,
            {
                "id": ident,
                "scope": actor.scope,
                "agent": actor.agent,
                "branch": actor.branch,
                "status": "completed",
                "request": ref,
                "response": loop.store.put_payload(response),
                "input_start": input_start,
                "input_ids": [],
                "tools": definitions,
                "origin": "cache-probe",
            },
            key="probe-turn:" + ident,
        )
        usage = response.get("usage") or {}
        receipt = loop.store.by_key("model-started:" + ident)
        report["cases"].append(
            {
                "arm": name,
                "actor": actor.scope,
                "stage": stage,
                "event": receipt["seq"],
                "seconds": seconds,
                "usage": usage,
                "response_cache_key": response.get("prompt_cache_key"),
                "routing": receipt["data"].get("routing"),
                "text": final_text(response),
                "model": response.get("model"),
                "request": receipt["data"]["request"],
            }
        )
        save()
        print(
            json.dumps(
                {
                    "arm": name,
                    "stage": stage,
                    "input": usage.get("input_tokens"),
                    "cached": usage.get("input_tokens_details", {}).get("cached_tokens"),
                    "seconds": round(seconds, 2),
                }
            ),
            flush=True,
        )
        return {"turn": ident, "request": ref, "tools": definitions, "include_response": True}

    def request(actor, extra):
        body, definitions, ref = loop.context.request(actor, [], extra=extra, with_source=True)
        body = {**body, "tool_choice": "none"}
        if count(encoded(body).decode()) > 12_000:
            raise ValueError("Probe input exceeded its small request budget")
        return body, loop.context.request_view(ref)["input_start"], definitions

    save()
    try:
        # Reverse arm order in repetition two; do not repeatedly rerun until a hit appears.
        for repetition, order in enumerate((("control", "affinity"), ("affinity", "control")), 1):
            for name in order:
                actor = Actor(f"probe-{name}-{repetition}")
                loop.agents.create(
                    actor.agent, "sol", "Measure cache continuity only.", principal=Actor("astra")
                )
                fixture = "\n".join(
                    f"Fixture row {i}: item {i + 7}, checked quantity {i * 3}, status recorded."
                    # Leave room for the evolving real role/catalog prefix while
                    # keeping the same 12k bound and all cache-continuation checks.
                    for i in range(64)
                )
                body, start, definitions = request(
                    actor,
                    [
                        {
                            "role": "user",
                            "content": "This is a synthetic cache-continuity probe. Do not research, call tools or send messages. "
                            "Read the fixed fixture below and reply with READY only.\n" + fixture,
                        }
                    ],
                )
                seed = await call(name, actor, "parent", body, start, definitions)
                child = loop.agents.fork(
                    actor,
                    actor.agent + "-fork",
                    seed,
                    "Cache probe only: retain the supplied fixture, do not use tools or investigate. Reply READY only.",
                    terra=False,
                )
                fork, start, definitions = request(
                    child, [{"role": "user", "content": "Reply READY only; no tools or research."}]
                )
                assert fork["input"][: len(body["input"])] == body["input"]
                assert {k: v for k, v in fork.items() if k != "input"} == {
                    k: v for k, v in body.items() if k != "input"
                }
                await call(name, child, "fork", fork, start, definitions)
                updated, start, definitions = request(
                    child,
                    [
                        {
                            "role": "developer",
                            "content": "Additional instruction for this probe: preserve the earlier fixture and reply READY only.",
                        },
                        {"role": "user", "content": "Acknowledge this update with READY only."},
                    ],
                )
                assert updated["input"][: len(fork["input"])] == fork["input"]
                assert {k: v for k, v in updated.items() if k != "input"} == {
                    k: v for k, v in fork.items() if k != "input"
                }
                await call(name, child, "appended-update", updated, start, definitions)
        report["status"] = "completed"
        report["prefix_checks"] = (
            "Every parent→fork and fork→instruction-update prefix/settings matched exactly"
        )
    except BaseException as exc:
        report.update(status="failed", error=type(exc).__name__ + ": " + str(exc))
        raise
    finally:
        await asyncio.gather(*(provider.aclose() for provider in providers.values()))
        report["ended"] = datetime.now(timezone.utc).isoformat()
        report["purchases"] = len(loop.store.events("model.started"))
        report["completed"] = len(loop.store.events("model.completed"))
        report["failed"] = len(loop.store.events("model.failed"))
        save()
        loop.store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.workspace.resolve(), args.out.resolve()))
