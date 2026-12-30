"""Task-scoped review of authored answer revisions; ordinary messages carry the work."""

from .agents import Actor, Agents
from .messages import addressed
from .store import atomic

FOLLOW_THROUGH = """# Review the delivered answer and continue the inquiry

The answer has reached the user. Revisit its explanation against the original
question, the shared findings and consequential unresolved work, including material
that was qualified or excluded. Record what you checked and your assessment in
explain_self; the delivery receipt is not itself that review.

- Decide whether each material gap supports a narrower statement, needs a concrete
  test, is contradicted or irrelevant for a stated reason, or is blocked on named
  evidence. An unsuccessful approach does not establish that all useful approaches
  are exhausted.
- Continue existing owned work or ask the responsible lead to launch the useful follow-up. Use the
  current board and ordinary messages. A backlog item is not running research.
- Send a correction or useful addition when the findings warrant it. If review
  finds no material change, retain that assessment without sending an empty status
  update. Keep genuine unresolved commitments visible when parking.

The purpose is to keep ownership of the question after giving a usable answer.
Publication does not finish pending investigations or justify marking them complete.
"""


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
    store.event(
        "answer.policy",
        "workspace",
        {"policy": policy, "continued_inquiry": True, "review_updates": True},
        key="answer-review-policy",
    )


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

    def review_updates(self):
        policy = self.store.by_key("answer-review-policy")
        return bool(
            (policy and policy["data"].get("review_updates"))
            or self.store.latest("answer.review_updates_policy", "astra")
        )

    def review_basis(self, actor, origin):
        row = self.findings(origin, actor.agent) if origin and not actor.branch else None
        return row["data"]["source"] if row else None

    def published_answers(self):
        cache = self.store.projections.setdefault(
            "published-answers",
            {"through": 0, "prepared": {}, "delivered": set(), "superseded": {}},
        )
        for row in self.store.events(after=cache["through"]):
            data = row["data"]
            if (
                row["kind"] == "message.prepared"
                and data["sender"] == "astra"
                and data["recipient"] == "user"
                and data["metadata"].get("answer")
                and data["metadata"].get("origin")
            ):
                cache["prepared"][row["subject"]] = data
            elif row["kind"] == "message.delivered":
                cache["delivered"].add(row["subject"])
            if row["kind"] == "message.prepared" and data["recipient"] == "astra":
                for origin in (data["metadata"].get("supersedes") or {}).get("tasks", []):
                    cache["superseded"][origin] = row["seq"]
            cache["through"] = row["seq"]
        return [p for ident, p in cache["prepared"].items() if ident in cache["delivered"]]

    def follow_through(self):
        """One initial review request per inquiry; subsequent work is ordinary async work."""
        policy = self.store.by_key("answer-review-policy")
        adoption = self.store.latest("answer.continuation_policy", "astra")
        if not adoption and (not policy or not policy["data"].get("continued_inquiry")):
            return
        after = (adoption or policy)["seq"]
        from .messages import Messages

        messages = Messages(self.store)
        for packet in self.published_answers():
            delivered = self.store.by_key("message-delivered:" + packet["id"])["seq"]
            if delivered <= after:
                continue  # An explicit contract upgrade does not reopen old answers.
            origin = packet["metadata"]["origin"]
            if self.store.projections["published-answers"]["superseded"].get(origin, 0) > delivered:
                continue  # Explicit user/owner cancellation takes precedence over a new review.
            key = "answer-follow-through:" + origin
            plan = self.store.by_key(key)
            if not plan:
                plan = self.store.event(
                    "answer.follow_through",
                    origin,
                    {
                        "answer": packet["id"],
                        "body": self.store.put(
                            FOLLOW_THROUGH + "\nDelivered answer: " + packet["id"], "text/markdown"
                        ),
                    },
                    key=key,
                )
            ident = "answer-follow-through-" + str(plan["seq"])
            if not self.store.by_key("message-delivered:" + ident):
                messages.deliver(
                    "system",
                    "astra",
                    self.store.read(plan["data"]["body"]).decode(),
                    message_id=ident,
                    kind="tool_result",
                    metadata={
                        "origin": origin,
                        "urgent": True,
                        "answer_follow_through": plan["data"]["answer"],
                    },
                )

    def inquiry_updates(self, actor, items, origin):
        """Retain shared findings once and current open work in the post-answer view."""
        if actor != Actor("astra"):
            return []
        from .board import TaskBoard

        seen = [
            i.get("content")
            for i in items
            if i.get("role") == "developer" and isinstance(i.get("content"), str)
        ]
        leads = sorted(self.leads(origin))
        updates = []
        for lead in leads:
            finding = self.findings(origin, lead)
            if finding:
                ref = self.store.reference(finding["data"]["source"])
                text = (
                    f"Shared findings retained for inquiry {origin}, from {lead} ({ref}):\n"
                    + self.store.read(finding["data"]["source"]).decode()
                )
                if text not in seen:
                    updates.append({"role": "developer", "content": text})
        header = "Continuing inquiry " + origin + ":\n"
        text = header + TaskBoard(self.store).open_work(origin, leads)
        previous = next((s for s in reversed(seen) if s.startswith(header)), None)
        if text != previous:
            updates.append({"role": "developer", "content": text})
        return updates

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
        if not draft["data"].get("review_updates"):
            findings = self.findings(origin, draft["data"]["lead"])
            if not findings or findings["data"]["source"] != draft["data"]["findings"]:
                raise ValueError(
                    "The lead's shared findings changed; propose and review a new candidate"
                )

    def known_findings(self, actor, turn, origin, lead, source):
        """A draft may use a consumed snapshot while other investigation continues."""
        return next(
            (
                row
                for row in reversed(self.store.events("answer.findings", origin))
                if row["data"]["lead"] == lead
                and row["data"]["source"] == source
                and self.store.by_key("message-delivered:" + row["data"]["message"])
                and self.consumed(row["data"]["message"], actor, turn)
            ),
            None,
        )

    def assessed_findings(self, draft, verdict):
        return verdict["data"].get("findings", draft["data"]["findings"])

    def agreement_current(self, draft, verdict):
        latest = self.findings(draft["subject"], draft["data"]["lead"])
        return bool(latest and latest["data"]["source"] == self.assessed_findings(draft, verdict))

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
                    "The final answer needs explicit review by your designated specialist lead. Send the actual "
                    "candidate to that lead with findings: SOURCE and answer_review: {action: propose, "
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
                raise PermissionError(
                    "The continuous coordinator proposes to a persistent specialist on this task"
                )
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
            updates = bool(turn.get("answer_review_updates"))
            if updates:
                if not finding or not self.known_findings(
                    actor, turn, origin, recipient, finding["source"]
                ):
                    raise ValueError(
                        "Attach a findings snapshot shared by this lead that you consumed"
                    )
            else:
                latest = self.findings(origin, recipient)
                if not finding or not latest or latest["data"]["source"] != finding["source"]:
                    raise ValueError("Attach the latest findings record shared by this lead")
                if not self.consumed(latest["data"]["message"], actor, turn):
                    raise ValueError("Read the lead's findings message before proposing the answer")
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
                    **({"review_updates": True} if updates else {}),
                    "attachments": [a for a in items if a["id"] != finding_attachment],
                },
                key="answer-proposal:" + job["id"],
            )
            ident = "answer" + str(row["seq"])
            atomic(self.agents.path(actor) / "outbound/reviews" / (ident + ".md"), body.encode())
            return {
                "answer_review": {"draft": ident, "action": "propose"},
                **({**metadata, "answer_review_updates": True} if updates else {}),
                "urgent": True,
            }
        if action not in ("agree", "revise") or set(control) - {"action", "draft"}:
            raise ValueError("A verdict uses action: agree or revise and draft: answerN")
        draft = self.draft(control.get("draft"))
        if actor != Actor(draft["data"]["lead"]) or recipient != "astra":
            raise PermissionError(
                "Only the designated persistent specialist can assess this candidate"
            )
        if draft["subject"] != origin or draft["data"]["epoch"] != self.user_epoch():
            raise ValueError("This candidate belongs to another task or user instruction")
        if not self.consumed(draft["data"]["message"], actor, turn):
            raise ValueError("Consume the actual candidate before assessing it")
        basis = None
        updates = bool(draft["data"].get("review_updates"))
        if action == "agree":
            self.current(draft, origin)
            if updates:
                latest = self.findings(origin, actor.agent)
                if not latest:
                    raise ValueError("Share the findings before assessing the answer")
                current = latest["data"]["source"]
                basis = finding["source"] if finding else draft["data"]["findings"]
                if not finding and current != basis:
                    raise ValueError(
                        "Findings changed: include findings: SOURCE_OR_PATH with an explicit "
                        "assessment of this same candidate, or request a revision if its text must change"
                    )
                if current != basis and turn.get("answer_review_base_findings") != current:
                    raise ValueError(
                        "Shared findings advanced while you were assessing; refresh this review"
                    )
            elif finding and finding["source"] != draft["data"]["findings"]:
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
                **({"findings": basis} if basis else {}),
            },
            key="answer-assessment:" + job["id"],
        )
        return {
            **metadata,
            "answer_review": control,
            **({"answer_review_updates": True} if updates else {}),
            **({"answer_reviewed_findings": self.store.reference(basis)} if basis else {}),
            "urgent": True,
        }

    def publication(self, actor, turn, ident):
        if actor != Actor("astra"):
            raise PermissionError("Only the continuous coordinator can publish the agreed answer")
        draft = self.draft(ident)
        self.current(draft, turn.get("origin"))
        verdict = self.verdict(draft)
        if not verdict or verdict["data"]["action"] != "agree":
            raise ValueError("The current candidate has no delivered explicit lead agreement")
        if not self.consumed(verdict["data"]["message"], actor, turn):
            raise ValueError("Consume the lead's actual assessment before publishing")
        if draft["data"].get("review_updates"):
            if not self.agreement_current(draft, verdict):
                raise ValueError(
                    "Findings changed after agreement; have the lead reassess this candidate against "
                    "the update. A new candidate is needed only if the answer text changes"
                )
            latest = self.findings(turn.get("origin"), draft["data"]["lead"])
            if not self.known_findings(
                actor, turn, turn.get("origin"), draft["data"]["lead"], latest["data"]["source"]
            ):
                raise ValueError(
                    "Consume the findings covered by the lead's agreement before publishing"
                )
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
        updates = (
            " Findings may evolve while questions are investigated. If the exact answer still "
            "stands, assess the same candidate and include findings: SOURCE_OR_PATH for an "
            "updated snapshot, explaining its impact. Request a new candidate when wording or "
            "conclusions need to change. Other question threads can continue."
            if metadata.get("answer_review_updates")
            else ""
        )
        if action == "propose":
            return prefix + (
                f"\nCandidate {draft}: the message body is the proposed user answer. Review it "
                "against the findings file, original question and underlying fork contributions. "
                "Assess material exclusions and their next steps. Agreement concerns this answer; "
                "it does not close continuing investigations. "
                "Reply with answer_review: {action: agree or revise, draft: " + draft + "} and "
                "your substantive assessment in the final body. Empty output is not agreement."
                + updates
            )
        return (
            prefix
            + f"\nAnswer review for {draft}: {action}. This verdict applies only to that revision."
            + (
                " Assessed findings: " + metadata["answer_reviewed_findings"] + "."
                if metadata.get("answer_reviewed_findings")
                else ""
            )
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
            stale = bool(
                verdict
                and verdict["data"]["action"] == "agree"
                and row["data"].get("review_updates")
                and not self.agreement_current(row, verdict)
            )
            latest = self.findings(origin, row["data"]["lead"]) if stale else None
            result.append(
                {
                    "id": ident,
                    "origin": origin,
                    "actor": "astra" if verdict and not stale else row["data"]["lead"],
                    "status": "findings_updated"
                    if stale
                    else verdict["data"]["action"]
                    if verdict
                    else "awaiting_review",
                    "message": verdict["data"]["message"]
                    if verdict and not stale
                    else row["data"]["message"],
                    **(
                        {"generation": self.store.reference(latest["data"]["source"])}
                        if latest
                        else {}
                    ),
                }
            )
        return result
