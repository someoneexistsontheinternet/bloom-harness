"""Authored delivery intentions and receipt-backed outcomes, without model wakes."""

from .agents import Actor, Agents
from .store import atomic, digest, encoded

HEADER = "Delivery receipts (sent means delivered to the recipient's inbox):\n"


class Outbox:
    def __init__(self, store):
        self.store = store

    def intend(self, actor, turn, job, recipient):
        previous = self.store.by_key("delivery-intent:" + job)
        if previous and previous["data"]["recipient"] is None and recipient is not None:
            if (
                previous["subject"] != actor.scope
                or previous["data"]["body"] != turn["final"]
                or previous["data"]["turn"] != turn["id"]
            ):
                raise ValueError("Delivery identity changed")
            self.store.event(
                "delivery.resolved",
                actor.scope,
                {"job": job, "recipient": recipient},
                key="delivery-resolved:" + job,
            )
            self.materialize(job)
            return previous
        row = self.store.event(
            "delivery.intent",
            actor.scope,
            {
                "turn": turn["id"],
                "origin": turn.get("origin"),
                "job": job,
                "recipient": recipient,
                "body": turn["final"],
            },
            key="delivery-intent:" + job,
        )
        self.materialize(job)
        return row

    def reject(self, job, reason, *, cancelled=False):
        intent = self.store.by_key("delivery-intent:" + job)
        if intent:
            self.store.event(
                "delivery.rejected",
                intent["subject"],
                {"job": job, "status": "cancelled" if cancelled else "failed", "reason": reason},
                key="delivery-rejected:" + job,
            )
            self.materialize(job)

    def materialize(self, job):
        intent = self.store.by_key("delivery-intent:" + job)
        if not intent:
            return
        outcome = self.outcome(intent)
        scope = intent["subject"]
        branch = self.store.latest("branch.created", scope)
        actor = Actor(branch["data"]["owner"], scope) if branch else Actor(scope)
        path = Agents(self.store).path(actor) / "outbound/receipts" / (outcome["id"] + ".md")
        body = (
            f"# Delivery {outcome['id']}\n\n"
            + "\n".join(
                f"{k}: {outcome.get(k)}"
                for k in ("actor", "recipient", "status", "turn", "origin", "job", "version")
            )
            + "\n\n"
            + str(outcome["reason"])
            + "\n"
        ).encode()
        if not path.exists() or path.read_bytes() != body:
            atomic(path, body)

    def outcome(self, intent):
        data = dict(intent["data"])
        resolved = self.store.by_key("delivery-resolved:" + data["job"])
        if resolved:
            data["recipient"] = resolved["data"]["recipient"]
        result = {
            **data,
            "id": "d" + str(intent["seq"]),
            "actor": intent["subject"],
            "version": resolved["seq"] if resolved else intent["seq"],
            "status": "pending",
            "reason": "Awaiting delivery",
        }
        message = "message_" + digest(encoded([data["turn"], data["recipient"]]))[:24]
        prepared = self.store.by_key("message-prepare:" + message)
        delivered = self.store.by_key("message-delivered:" + message)
        if (
            prepared
            and delivered
            and prepared["data"]["body"] == data["body"]
            and prepared["data"]["metadata"].get("sender_job") == data["job"]
        ):
            channel = self.store.by_key("cli-output:" + message)
            return {
                **result,
                "status": "delivered",
                "message": message,
                "version": delivered["seq"],
                "reason": "Recipient inbox receipt",
                "cli_displayed": bool(channel),
            }
        rejected = self.store.by_key("delivery-rejected:" + data["job"])
        if rejected:
            return {**result, **rejected["data"], "version": rejected["seq"]}
        job = self.store.latest("job.state", data["job"])
        if job and job["data"]["status"] in ("failed", "cancelled", "uncertain", "completed"):
            state = job["data"]
            return {
                **result,
                "version": job["seq"],
                "status": ("missing" if data["recipient"] else "uncertain")
                if state["status"] == "completed"
                else state["status"],
                "reason": state.get("error")
                or state.get("reason")
                or "Tool completed without a matching delivery receipt",
            }
        return result

    def outcomes(self, actor=None):
        scope = actor.scope if isinstance(actor, Actor) else actor
        return [self.outcome(row) for row in self.store.events("delivery.intent", scope)]

    def recover(self):
        for row in self.store.events("delivery.intent"):
            self.materialize(row["data"]["job"])

    def updates(self, actor, items, *, after=0):
        """Deduplicate against actual retained input, not a separate presumed memory."""
        seen = set()
        for item in items:
            text = item.get("content")
            if (
                item.get("role") == "developer"
                and isinstance(text, str)
                and text.startswith(HEADER)
            ):
                seen.update(text.splitlines())
        lines = []
        for outcome in self.outcomes(actor):
            # Old terminal outcomes disappear with the history they accompanied.
            if outcome["version"] <= after and outcome["status"] != "pending":
                continue
            line = (
                f"| {outcome['id']}:{outcome['version']} | "
                f"{outcome['recipient'] or '(unresolved)'} | {outcome['status']} |"
            )
            if line in seen:
                continue
            lines.append(line)
        return (
            [
                {
                    "role": "developer",
                    "content": HEADER
                    + "Exact details: outbound/receipts/dNUMBER.md. Pending is not sent.\n"
                    + "| receipt:revision | recipient | outcome |\n|---|---|---|\n"
                    + "\n".join(lines),
                }
            ]
            if lines
            else []
        )

    def audit(self, actor=None):
        outcomes = self.outcomes(actor)
        tracked = {r["turn"] for r in outcomes}
        untracked = []
        legacy = []
        for turn in self.store.current("turn.state"):
            if actor and turn["scope"] != actor:
                continue
            if not turn.get("final"):
                continue
            if any(
                (turn.get("context_request") or {}).get(k)
                for k in ("inbox_review", "reader_review")
            ):
                continue
            if turn.get("message_has_body", bool(self.store.read(turn["final"]).strip())):
                if not turn.get("delivery_receipts"):
                    legacy.append(turn["id"])
                    continue
                if turn["id"] in tracked:
                    continue
                untracked.append(
                    {
                        "turn": turn["id"],
                        "actor": turn["scope"],
                        "state": turn["status"],
                        "error": turn.get("error"),
                    }
                )
        unresolved = [
            r["id"] for r in outcomes if r["status"] in ("pending", "uncertain", "missing")
        ]
        return {
            "outcomes": outcomes,
            "untracked_authored_turns": untracked,
            "unresolved": unresolved,
            "legacy_authored_turns": legacy,
            "complete": not legacy and not untracked and not unresolved,
            "all_delivered": not legacy
            and not untracked
            and all(r["status"] == "delivered" for r in outcomes),
            "scope": "Turns prepared with delivery_receipts; historical turns remain unmodified",
        }
