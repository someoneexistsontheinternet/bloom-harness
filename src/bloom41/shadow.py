"""Checked context generations: read-only probes, exact catch-up and atomic publication."""

import asyncio

from .agents import Actor
from .messages import addressed
from .models import final_text, visible
from .store import digest, encoded
from .tokens import count

PROBE = """Read-only continuity assessment. No tools will be executed. Put a concise factual account
in your final response of the user's goals, active commitments, important constraints, corrections,
known findings and unresolved questions represented in this reconstructed view. Identify information
you would need to retrieve before continuing. Do not perform the task or publish memory."""
ALIGN = """Read-only context handover check. No tools will be executed. Compare the proposed view
and its continuity assessment with the work represented in your saved context. Raw tool output may
be replaced by usable references, but consequential constraints, corrections, findings and unfinished
obligations must remain available. Pending messages will still arrive through the normal inbox.
Return a final message with front matter `alignment: accept` or `alignment: revise`, followed by
your concrete assessment. Do not call tools, send reports or execute any work."""


class Cutovers:
    def __init__(self, context, models, *, threshold=0, timeout=120):
        self.context, self.store, self.models = context, context.store, models
        self.agents, self.threshold, self.timeout = context.agents, threshold, timeout

    def latest(self, actor):
        return self.store.latest("context.shadow_started", actor.scope)

    def terminal(self, row):
        ident = row["data"]["id"]
        return self.store.by_key("shadow-promoted:" + ident) or self.store.by_key(
            "shadow-rejected:" + ident
        )

    def signature(self, actor):
        def key(kind, scope):
            row = self.store.latest(kind, scope)
            return row["key"] if row else None

        return {
            "snapshot": key("context.snapshot", actor.scope),
            "history": key("history.appended", actor.scope),
            "private_memory": key("memory.accepted", actor.agent),
            "shared_memory": key("memory.accepted", "shared"),
            "outbox": max((o["version"] for o in self.context.outbox.outcomes(actor)), default=0),
        }

    def prepare(self, actor, packages=(), *, force=False):
        if actor.branch or self.agents.get(actor)["role"] not in ("astra", "sol"):
            return None
        previous = self.latest(actor)
        if previous and not self.terminal(previous):
            return previous
        if not force and self.threshold <= 0:
            return None
        items = self.context.working_history(actor)
        size = count(encoded(visible(items)).decode())
        snapshot = self.context.snapshot(actor)
        floor = snapshot["data"].get("working_tokens", 0)
        if not force and (size < self.threshold or size < floor + 32768):
            return None
        if (
            previous
            and not force
            and previous["data"]["base_snapshot"] == snapshot["key"]
            and size < previous["data"]["trigger_tokens"] + 32768
        ):
            return None
        remaining = self.models.allowance()
        if remaining is not None and remaining < 3:
            return None  # Preserve a normal owner turn; this maintenance needs two checks.
        old, _, old_source = self.context.request(actor, [], with_source=True)
        base_history = self.store.latest("history.appended", actor.scope)
        through = base_history["seq"] if base_history else snapshot["data"]["through"]
        candidate = self.context.reboot_prefix(actor)
        ident = (
            "shadow_"
            + digest(encoded([actor.scope, snapshot["key"], through, self.signature(actor)]))[:24]
        )
        pending = self.context.reference_messages(packages)
        probe = {**old, "input": candidate + pending + [{"role": "user", "content": PROBE}]}
        data = {
            "id": ident,
            "owner": actor.agent,
            "base_snapshot": snapshot["key"],
            "base_through": through,
            "trigger_tokens": size,
            "candidate_tokens": count(encoded(visible(candidate)).decode()),
            "candidate": self.store.put_payload(candidate),
            "old_request": old_source,
            "pending": self.store.put_payload(pending),
            "probe_request": self.store.put_payload(probe),
            "origin": self.agents.task_origin(actor, packages) if packages else None,
            "threshold": self.threshold,
        }
        return self.store.event(
            "context.shadow_started", actor.scope, data, key="shadow-started:" + ident
        )

    def reject(self, row, reason, **details):
        plan = row["data"]
        key = "shadow-rejected:" + plan["id"]
        previous = self.store.by_key(key)
        if previous:
            return previous
        return self.store.event(
            "context.shadow_rejected",
            row["subject"],
            {"id": plan["id"], "reason": reason, **details},
            key=key,
        )

    async def check(self, row):
        plan, actor = row["data"], Actor(row["data"]["owner"])
        ident = plan["id"]
        previous = self.store.by_key("shadow-checked:" + ident)
        if previous or self.terminal(row):
            return previous or self.terminal(row)
        if plan["candidate_tokens"] >= plan["trigger_tokens"] * 0.9:
            return self.reject(row, "Reconstructed view does not materially reduce context")
        role = self.agents.get(actor)["role"]
        try:
            async with asyncio.timeout(self.timeout):
                probe = await self.models.call(
                    actor,
                    self.store.json(plan["probe_request"]),
                    call_id=ident + "_probe",
                    purpose="shadow_probe",
                    profile=role,
                    origin=plan["origin"],
                )
            if (
                any(i.get("type") == "function_call" for i in probe.get("output", []))
                or not final_text(probe).strip()
            ):
                return self.reject(
                    row, "Continuity probe requested actions or returned no assessment"
                )
            alignment = self.store.by_key("shadow-alignment-request:" + ident)
            if not alignment:
                original = self.store.json(plan["old_request"])
                prompt = (
                    ALIGN
                    + "\n\nProposed retained view:\n"
                    + encoded(self.store.json(plan["candidate"])).decode()
                    + "\n\nCandidate assessment:\n"
                    + final_text(probe)
                )
                request = {
                    **original,
                    "input": original["input"]
                    + self.store.json(plan["pending"])
                    + [{"role": "user", "content": prompt}],
                }
                alignment = self.store.event(
                    "context.shadow_alignment",
                    actor.scope,
                    {"id": ident, "request": self.store.put_payload(request)},
                    key="shadow-alignment-request:" + ident,
                )
            async with asyncio.timeout(self.timeout):
                response = await self.models.call(
                    actor,
                    self.store.json(alignment["data"]["request"]),
                    call_id=ident + "_alignment",
                    purpose="shadow_alignment",
                    profile=role,
                    origin=plan["origin"],
                )
            if any(i.get("type") == "function_call" for i in response.get("output", [])):
                return self.reject(row, "Alignment check proposed actions; none were executed")
            _, header = addressed(final_text(response))
            if header.get("alignment") != "accept":
                return self.reject(
                    row,
                    "Owner requested revision of the reconstructed view",
                    assessment=self.store.put(final_text(response), "text/plain"),
                )
            completed = self.models.completion(ident + "_alignment")
            return self.store.event(
                "context.shadow_checked",
                actor.scope,
                {
                    "id": ident,
                    "approval": completed["key"],
                    "assessment": self.store.put(final_text(response), "text/plain"),
                },
                key="shadow-checked:" + ident,
            )
        except asyncio.CancelledError:
            self.reject(row, "Shadow check cancelled; original purchase receipts retained")
            raise
        except Exception as exc:
            return self.reject(
                row,
                "Shadow check failed; no automatic retry",
                error=type(exc).__name__ + ": " + str(exc),
            )

    def promote(self, row):
        plan, actor = row["data"], Actor(row["data"]["owner"])
        ident = plan["id"]
        done = self.store.by_key("shadow-promoted:" + ident)
        if done:
            return done
        adopted = self.store.by_key("shadow-snapshot:" + ident)
        checked = self.store.by_key("shadow-checked:" + ident)
        if not adopted:
            if any(
                t["status"] in ("prepared", "responded", "blocked")
                for t in self.store.current("turn.state", scope=actor.scope)
            ):
                return None
            if not checked or self.terminal(row):
                return None
            base = self.context.snapshot(actor)
            if base["key"] != plan["base_snapshot"]:
                return self.reject(row, "A newer context generation superseded this candidate")
            # Build outside the writer lock; only the final version comparison is atomic.
            expected = self.signature(actor)
            prefix = self.store.json(plan["candidate"])
            later = self.store.events("history.appended", actor.scope, after=plan["base_through"])
            for item in later:
                prefix += self.store.json(item["data"]["items"])
            prefix += self.context.memory_updates(actor, prefix)
            prefix += self.context.outbox.updates(actor, prefix, after=0)
            through = later[-1]["seq"] if later else plan["base_through"]
            size = count(encoded(visible(prefix)).decode())
            current_size = count(encoded(visible(self.context.working_history(actor))).decode())
            if size >= 1_000_000 - 65536 or size >= current_size * 0.95:
                return self.reject(
                    row, "Caught-up view no longer provides a useful reduction", working_tokens=size
                )
            data = {
                **base["data"],
                "prefix": self.store.put_payload(prefix),
                "through": through,
                "mode": "rebooted",
                "replaced_snapshot": base["key"],
                "shadow": ident,
                "approval": checked["data"]["approval"],
                "working_tokens": size,
                "readings": [],
                "activity": {},
                "readings_in_prefix": True,
            }
            adopted = self.store.compare_and_event(
                lambda: self.signature(actor) == expected,
                "context.snapshot",
                actor.scope,
                data,
                key="shadow-snapshot:" + ident,
            )
            if not adopted:
                return None  # New evidence arrived during assembly; catch up again without another purchase.
        return self.store.event(
            "context.shadow_promoted",
            actor.scope,
            {
                "id": ident,
                "snapshot_key": adopted["key"],
                "retired_through": adopted["data"]["through"],
                "working_tokens": adopted["data"]["working_tokens"],
            },
            key="shadow-promoted:" + ident,
        )
