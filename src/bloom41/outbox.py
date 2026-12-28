"""Authored delivery intentions and receipt-backed outcomes, without model wakes."""

from .agents import Actor, Agents
from .store import atomic, digest, encoded

HEADER = "Delivery receipts (sent means delivered to the recipient's inbox):\n"


class Outbox:
    def __init__(self, store):
        self.store = store

    def intend(self, actor, turn, job, recipient, *, message=None):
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
                **({"message": message} if message else {}),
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

    def matching_message(self, intent, data):
        """Resolve exact author/job/body identity, including pre-binding publications."""
        message = data.get("message") or (
            "message_" + digest(encoded([data["turn"], data["recipient"]]))[:24]
        )
        prepared = self.store.by_key("message-prepare:" + message)
        candidates = [prepared] if prepared else []
        if not prepared and not data.get("message"):
            # Older approved answers used final_answerN but their intentions did
            # not retain that ID. Find the recorded effect without replaying it.
            candidates = [
                self.store.by_key(row["key"])
                for row in self.store.db.execute(
                    "SELECT key FROM events WHERE kind='message.prepared' "
                    "AND json_extract(data, '$.metadata.sender_job')=?",
                    (data["job"],),
                )
            ]
        matches = [
            row
            for row in candidates
            if row["data"]["body"] == data["body"]
            and row["data"]["sender"] == intent["subject"]
            and row["data"]["recipient"] == data["recipient"]
            and row["data"]["metadata"].get("turn") == data["turn"]
            and row["data"]["metadata"].get("sender_job") == data["job"]
        ]
        return matches[0] if len(matches) == 1 else None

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
        prepared = self.matching_message(intent, data)
        message = prepared["subject"] if prepared else None
        delivered = self.store.by_key("message-delivered:" + message) if message else None
        if delivered:
            channel = self.store.by_key("cli-output:" + message)
            reconciled = self.store.by_key("delivery-reconciled:" + data["job"])
            return {
                **result,
                "status": "delivered",
                "message": message,
                "version": reconciled["seq"] if reconciled else delivered["seq"],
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

    def preparation(self, row):
        data = row["data"]
        used = self.store.by_key("draft-used:" + data["job"])
        redirected = self.store.by_key("draft-redirected:" + data["job"])
        outcome = used or redirected
        return {
            **data,
            "id": "p" + str(row["seq"]),
            "actor": row["subject"],
            "version": outcome["seq"] if outcome else row["seq"],
            "status": "delivered" if used else "redirected" if redirected else "prepared",
            "message": outcome["data"]["message"] if outcome else None,
        }

    def preparations(self, actor=None):
        scope = actor.scope if isinstance(actor, Actor) else actor
        return [self.preparation(row) for row in self.store.events("message.draft", scope)]

    def materialize_preparation(self, job):
        row = self.store.by_key("draft:" + job)
        if not row:
            return
        value = self.preparation(row)
        branch = self.store.latest("branch.created", row["subject"])
        actor = Actor(branch["data"]["owner"], row["subject"]) if branch else Actor(row["subject"])
        path = Agents(self.store).path(actor) / "outbound/receipts" / (value["id"] + ".md")
        text = (
            f"# Message preparation {value['id']}\n\n"
            + "\n".join(
                f"{k}: {value.get(k)}"
                for k in ("actor", "recipient", "status", "origin", "turn", "job", "message")
            )
            + "\n\nPrepared content alone is not a delivered message.\n"
        ).encode()
        if not path.exists() or path.read_bytes() != text:
            atomic(path, text)

    def preparation_closed(self, job):
        return self.store.by_key("draft-used:" + job) or self.store.by_key(
            "draft-redirected:" + job
        )

    def preparation_signature(self, job):
        """Compare frozen payloads, never assume repeated arguments mean equal results."""
        row = self.store.by_key("draft:" + job["id"])
        if not row:
            return None
        data = row["data"]
        payloads = []
        for ident in data["attachments"]:
            attachment = self.store.by_key(ident)
            if not attachment or attachment["subject"] != row["subject"]:
                return None
            value = dict(attachment["data"])
            for key in ("id", "job"):
                value.pop(key, None)
            # Default provenance names the preparation job; all source/path,
            # reading selection and other provenance remains part of equality.
            if value.get("provenance") == {"job": job["id"]}:
                value["provenance"] = {}
            payloads.append(value)
        return encoded([job["name"], data["recipient"], job["arguments"], payloads])

    def recover(self):
        for row in self.store.events("delivery.intent"):
            outcome = self.outcome(row)
            rejected = self.store.by_key("delivery-rejected:" + row["data"]["job"])
            if outcome["status"] == "delivered" and rejected:
                self.store.event(
                    "delivery.reconciled",
                    row["subject"],
                    {
                        "job": row["data"]["job"],
                        "message": outcome["message"],
                        "previous": rejected["key"],
                        "receipt": "message-delivered:" + outcome["message"],
                    },
                    key="delivery-reconciled:" + row["data"]["job"],
                )
            self.materialize(row["data"]["job"])
        for row in self.store.events("message.draft"):
            self.materialize_preparation(row["data"]["job"])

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
        for preparation in self.preparations(actor):
            if preparation["version"] <= after and preparation["status"] != "prepared":
                continue
            line = (
                f"| {preparation['id']}:{preparation['version']} | "
                f"{preparation['recipient']} | "
                + (
                    "prepared; no body delivered"
                    if preparation["status"] == "prepared"
                    else "preparation " + preparation["status"]
                )
                + " |"
            )
            if line not in seen:
                lines.append(line)
        return (
            [
                {
                    "role": "developer",
                    "content": HEADER
                    + "Exact details: outbound/receipts/dNUMBER.md or pNUMBER.md. Pending/prepared is not sent.\n"
                    + "| receipt:revision | recipient | outcome |\n|---|---|---|\n"
                    + "\n".join(lines),
                }
            ]
            if lines
            else []
        )

    def audit(self, actor=None):
        actor = actor.scope if isinstance(actor, Actor) else actor
        outcomes = self.outcomes(actor)
        preparations = self.preparations(actor)
        unused = [p for p in preparations if p["status"] == "prepared"]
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
            if self.store.read(turn["final"]).strip():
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
            "preparations": preparations,
            "unused_preparations": unused,
            "complete": not legacy and not untracked and not unresolved and not unused,
            "all_delivered": not legacy
            and not untracked
            and not unused
            and all(r["status"] == "delivered" for r in outcomes),
            "scope": "Turns prepared with delivery_receipts; historical turns remain unmodified",
        }
