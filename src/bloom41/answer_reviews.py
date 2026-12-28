"""Task-scoped review of authored answer revisions; ordinary messages carry the work."""

from .agents import Actor, Agents
from .messages import addressed
from .store import atomic


def configure(store, policy):
    if policy == "cli-default":
        if store.by_key("answer-review-policy") or store.events("agent.created"):
            return
        policy = "required"
    if policy is None:
        return
    if policy not in ("required", "off"):
        raise ValueError("Choose required or off answer review")
    old = store.by_key("answer-review-policy")
    if old:
        if old["data"]["policy"] != policy:
            raise ValueError("This workspace retains its recorded answer-review policy")
        return
    if store.events("agent.created"):
        raise ValueError("Select answer review when creating a fresh workspace")
    store.event("answer.policy", "workspace", {"policy": policy}, key="answer-review-policy")


def content(text):
    """The authored prose, without routing/control front matter; retain its exact bytes."""
    addressed(text)
    lines = text.splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
        return "".join(lines[end + 1 :]).lstrip("\r\n")
    return text


class AnswerReviews:
    def __init__(self, store):
        self.store = store
        self.agents = Agents(store)

    def enabled(self):
        row = self.store.by_key("answer-review-policy")
        return bool(row and row["data"]["policy"] == "required")

    def user_epoch(self):
        # Read the rebuildable projection without materializing every historical
        # message payload on each scheduler tick.
        row = self.store.db.execute(
            "SELECT subject FROM events WHERE kind='message.prepared' "
            "AND json_extract(data, '$.sender')='user' "
            "AND json_extract(data, '$.recipient')='astra' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None

    def leads(self, origin):
        owners = {a["id"] for a in self.agents.all() if a["role"] == "sol"}
        return {
            r["data"]["recipient"]
            for r in self.store.events("message.prepared")
            if r["data"]["sender"] == "astra"
            and r["data"]["recipient"] in owners
            and r["data"]["metadata"].get("origin") == origin
            and self.store.by_key("message-delivered:" + r["subject"])
        }

    def findings(self, origin, lead):
        return next(
            (
                r
                for r in reversed(self.store.events("answer.findings", origin))
                if r["data"]["lead"] == lead
                and self.store.by_key("message-delivered:" + r["data"]["message"])
            ),
            None,
        )

    def draft(self, ident):
        if not isinstance(ident, str) or not ident.startswith("answer") or not ident[6:].isdigit():
            raise ValueError("Use the answerN identifier supplied with the candidate")
        row = next(
            (r for r in self.store.events("answer.proposed") if r["seq"] == int(ident[6:])), None
        )
        if not row:
            raise ValueError("Unknown answer revision")
        return row

    def latest(self, origin):
        return self.store.latest("answer.proposed", origin)

    def verdict(self, draft):
        return next(
            (
                r
                for r in reversed(self.store.events("answer.assessed", draft["subject"]))
                if r["data"]["draft"] == "answer" + str(draft["seq"])
                and self.store.by_key("message-delivered:" + r["data"]["message"])
            ),
            None,
        )

    def consumed(self, message, actor, turn):
        packet = self.store.by_key("message-prepare:" + message)
        receipt = self.store.by_key("message-consumed:" + message)
        if not packet or packet["data"]["recipient"] != actor.scope:
            return False
        if message in turn.get("input_ids", []):
            return True
        if not receipt:
            return False
        old = self.store.latest("turn.state", receipt["data"]["turn"])
        return bool(old and old["data"]["scope"] == actor.scope)

    def current(self, draft, origin):
        if draft["subject"] != origin or draft["data"]["epoch"] != self.user_epoch():
            raise ValueError("The candidate belongs to an earlier user instruction or task")
        if self.latest(origin)["seq"] != draft["seq"]:
            raise ValueError("A newer candidate replaced this answer; review that revision")
        findings = self.findings(origin, draft["data"]["lead"])
        if not findings or findings["data"]["source"] != draft["data"]["findings"]:
            raise ValueError("Sol's shared findings changed; propose and review a new candidate")

    def prepare(self, actor, turn, job, recipient, text, items, finding_attachment=None):
        """Freeze review decisions before message delivery; they count only once delivered."""
        _, header = addressed(text)
        origin = turn.get("origin")
        control = header.get("answer_review")
        metadata = {}
        finding = next((a for a in items if a["id"] == finding_attachment), None)
        if "findings" in header and not finding:
            raise ValueError("The findings header must attach its exact nonempty text file")
        if finding:
            raw = self.store.read(finding["source"]).decode()
            if not raw.strip():
                raise ValueError("The findings record cannot be empty")
            # It remains an ordinary authorized attachment when forwarded to
            # another recipient. Only the lead-to-Astra copy advances the record
            # used for answer finalization; a fork cannot replace its owner's view.
            metadata["answer_findings"] = self.store.reference(finding["source"])
            if (
                origin
                and not actor.branch
                and self.agents.get(actor)["role"] == "sol"
                and recipient == "astra"
                and actor.agent in self.leads(origin)
            ):
                self.store.event(
                    "answer.findings",
                    origin,
                    {"lead": actor.agent, "source": finding["source"], "message": job["message"]},
                    key="answer-findings:" + job["id"],
                )
        if not control:
            if (
                turn.get("answer_review_required")
                and actor == Actor("astra")
                and recipient == "user"
                and header.get("kind") == "answer"
                and self.leads(origin)
            ):
                raise ValueError(
                    "The final answer needs explicit review by your lead Sol. Send the actual "
                    "candidate to Sol with findings: SOURCE and answer_review: {action: propose, "
                    "changes: YOUR_PUBLIC_CHANGE_NOTE}. After consuming its agreement, publish "
                    "with send_message(recipient='user', approved_answer='answerN') and empty "
                    "final text. Progress and provisional messages remain available."
                )
            return metadata
        if not isinstance(control, dict):
            raise ValueError("answer_review must be a mapping")
        action = control.get("action")
        body = content(text)
        if not body.strip() or not origin:
            raise ValueError("Review messages need actual final-field content and a task origin")
        if action == "propose":
            if set(control) - {"action", "changes"}:
                raise ValueError("A proposal uses action: propose and changes: your change note")
            if actor != Actor("astra") or recipient not in self.leads(origin):
                raise PermissionError("Continuous Astra proposes to a persistent Sol on this task")
            epoch = turn.get("answer_review_epoch", self.user_epoch())
            if epoch != self.user_epoch():
                raise ValueError(
                    "New user instructions arrived while this candidate was being written"
                )
            note = self.store.by_key("turn-explained:" + turn["id"])
            changes = control.get("changes") or header.get("explain_self")
            if not changes and note:
                changes = self.store.read(note["data"]["explanation"]).decode()
            if not isinstance(changes, str) or not changes.strip():
                raise ValueError("Explain substantive changes, exclusions and remaining issues")
            latest = self.findings(origin, recipient)
            if not finding or not latest or latest["data"]["source"] != finding["source"]:
                raise ValueError("Attach the latest findings record shared by this Sol")
            if not self.consumed(latest["data"]["message"], actor, turn):
                raise ValueError("Read Sol's findings message before proposing the answer")
            row = self.store.event(
                "answer.proposed",
                origin,
                {
                    "lead": recipient,
                    "epoch": epoch,
                    "turn": turn["id"],
                    "message": job["message"],
                    "body": self.store.put(body, "text/plain"),
                    "changes": self.store.put(changes, "text/plain"),
                    "findings": finding["source"],
                    "attachments": [a for a in items if a["id"] != finding_attachment],
                },
                key="answer-proposal:" + job["id"],
            )
            ident = "answer" + str(row["seq"])
            atomic(self.agents.path(actor) / "outbound/reviews" / (ident + ".md"), body.encode())
            return {"answer_review": {"draft": ident, "action": "propose"}, "urgent": True}
        if action not in ("agree", "revise") or set(control) - {"action", "draft"}:
            raise ValueError("A verdict uses action: agree or revise and draft: answerN")
        draft = self.draft(control.get("draft"))
        if actor != Actor(draft["data"]["lead"]) or recipient != "astra":
            raise PermissionError("Only the designated persistent Sol can assess this candidate")
        if draft["subject"] != origin or draft["data"]["epoch"] != self.user_epoch():
            raise ValueError("This candidate belongs to another task or user instruction")
        if not self.consumed(draft["data"]["message"], actor, turn):
            raise ValueError("Consume the actual candidate before assessing it")
        if action == "agree":
            self.current(draft, origin)
            if finding and finding["source"] != draft["data"]["findings"]:
                raise ValueError("Changed findings need a revised candidate, not agreement")
        self.store.event(
            "answer.assessed",
            origin,
            {
                "draft": control["draft"],
                "action": action,
                "turn": turn["id"],
                "assessment": self.store.put(body, "text/plain"),
                "message": job["message"],
            },
            key="answer-assessment:" + job["id"],
        )
        return {**metadata, "answer_review": control, "urgent": True}

    def publication(self, actor, turn, ident):
        if actor != Actor("astra"):
            raise PermissionError("Only continuous Astra can publish the agreed answer")
        draft = self.draft(ident)
        self.current(draft, turn.get("origin"))
        verdict = self.verdict(draft)
        if not verdict or verdict["data"]["action"] != "agree":
            raise ValueError("The current candidate has no delivered explicit Sol agreement")
        if not self.consumed(verdict["data"]["message"], actor, turn):
            raise ValueError("Consume Sol's actual assessment before publishing")
        if self.store.read(turn["final"]).strip():
            raise ValueError(
                "Publishing reuses the reviewed final-field draft; leave final text empty"
            )
        return draft, verdict

    @staticmethod
    def notice(metadata):
        prefix = (
            "\nShared findings revision: " + metadata["answer_findings"]
            if metadata.get("answer_findings")
            else ""
        )
        review = metadata.get("answer_review")
        if not review:
            return prefix
        action, draft = review["action"], review["draft"]
        if action == "propose":
            return prefix + (
                f"\nCandidate {draft}: the message body is the proposed user answer. Review it "
                "against the findings file, original question and underlying fork contributions. "
                "Reply with answer_review: {action: agree or revise, draft: " + draft + "} and "
                "your substantive assessment in the final body. Empty output is not agreement."
            )
        return (
            prefix
            + f"\nAnswer review for {draft}: {action}. This verdict applies only to that revision."
        )

    def pending(self):
        rows = {r["subject"]: r for r in self.store.events("answer.proposed")}
        epoch = self.user_epoch() if rows else None
        result = []
        for origin, row in rows.items():
            ident = "answer" + str(row["seq"])
            if row["data"]["epoch"] != epoch:
                continue
            if self.store.by_key("message-delivered:final_" + ident):
                continue
            verdict = self.verdict(row)
            result.append(
                {
                    "id": ident,
                    "origin": origin,
                    "actor": "astra" if verdict else row["data"]["lead"],
                    "status": verdict["data"]["action"] if verdict else "awaiting_review",
                    "message": verdict["data"]["message"] if verdict else row["data"]["message"],
                }
            )
        return result
