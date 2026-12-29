"""Historical task reviews return opinions; the current owner applies exact revisions."""

import re

from .agents import Actor, Agents
from .checkpoints import Checkpoints
from .memory_files import MemoryFiles, STATUSES
from .messages import Messages
from .store import digest


class TaskReviews:
    def __init__(self, store):
        self.store, self.agents = store, Agents(store)
        self.messages, self.memory = Messages(store), MemoryFiles(store)

    def resolve(self, ident):
        if isinstance(ident, str) and re.fullmatch(r"rv\d+", ident):
            row = self.store.db.execute(
                "SELECT * FROM events WHERE seq=? AND kind='task.review_requested'",
                (int(ident[2:]),),
            ).fetchone()
            return self.store.decode(row)
        return self.store.latest("task.review_requested", ident)

    def reports(self, plan, *, consumed=False):
        view = self.view()
        result = []
        for row in view["reports"].get(plan["branch"], {}).values():
            packet = row["data"]
            if (
                packet["sender"] != plan["branch"]
                or packet["recipient"] != plan["owner"]
                or packet["kind"] != "message"
            ):
                continue
            if packet["id"] not in view["delivered"]:
                continue
            if consumed and packet["id"] not in view["consumed"]:
                continue
            lines = self.store.read(packet["body"]).decode().splitlines()
            if lines and lines[0].strip() == "---":
                end = next(
                    (i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines)
                )
                lines = lines[end + 1 :]
            if any(line.strip() for line in lines):
                result.append(row)
        return result

    def view(self):
        cache = self.store.projections.setdefault(
            "task-review-state",
            {
                "through": 0,
                "plans": {},
                "branches": set(),
                "reports": {},
                "delivered": set(),
                "consumed": set(),
                "turns": {},
            },
        )
        for row in self.store.events(after=cache["through"]):
            kind, data = row["kind"], row["data"]
            if kind == "task.review_requested":
                cache["plans"][row["subject"]] = row
                cache["branches"].add(data["branch"])
            elif (
                kind == "message.prepared"
                and data["sender"] in cache["branches"]
                and data["kind"] == "message"
            ):
                cache["reports"].setdefault(data["sender"], {})[row["subject"]] = row
            elif kind == "message.delivered":
                cache["delivered"].add(row["subject"])
            elif kind == "message.consumed":
                cache["consumed"].add(row["subject"])
            elif kind == "turn.state" and data.get("scope") in cache["branches"]:
                cache["turns"][row["subject"]] = data
            cache["through"] = row["seq"]
        return cache

    def answer_evidence(self, actor, task_id, turn):
        """Freeze already-known answer evidence for this task, without importing private peer work."""
        from .answer_reviews import AnswerReviews, content

        reviews = AnswerReviews(self.store)
        published = [p for p in reviews.published_answers() if p["metadata"]["origin"] == task_id]
        if not published:
            return []
        anchor = published[-1]
        start = self.store.by_key("message-prepare:" + anchor["id"])["seq"]
        known = set()
        if actor != Actor("astra"):
            for row in self.store.events("message.prepared"):
                packet = row["data"]
                if (
                    packet["sender"] == "astra"
                    and packet["recipient"] == actor.scope
                    and packet["metadata"].get("origin") == task_id
                    and reviews.consumed(packet["id"], actor, turn)
                ):
                    known.add(content(self.store.read(packet["body"]).decode()))
        result = []
        for row in self.store.events("message.prepared", after=start - 1):
            packet = row["data"]
            receipt = self.store.by_key("message-delivered:" + packet["id"])
            if (
                packet["sender"] != "astra"
                or packet["recipient"] != "user"
                or packet["metadata"].get("origin") != task_id
                or not receipt
            ):
                continue
            body = content(self.store.read(packet["body"]).decode())
            if actor != Actor("astra") and body not in known:
                continue
            result.append(
                {"message": packet["id"], "body": packet["body"], "receipt": receipt["seq"]}
            )
        return result

    def propose(self, actor, job, arguments, turn):
        if actor.branch or self.agents.get(actor)["role"] not in ("astra", "sol"):
            raise PermissionError("The persistent task owner requests a revision review")
        if (
            job.get("parent")
            or job["name"] != "review_task"
            or {k: v for k, v in job["arguments"].items() if v is not None} != arguments
        ):
            raise PermissionError("Use the owner's declared review_task action")
        ident = "review_" + digest(job["id"].encode())[:24]
        prior = self.store.latest("task.review_requested", ident)
        if prior:
            if prior["data"]["owner"] != actor.agent or prior["data"]["arguments"] != arguments:
                raise ValueError("Review operation changed identity or arguments")
            return self.start(actor, prior)
        path = arguments["path"]
        if not path.startswith("memory/L1/"):
            raise ValueError("Review a task definition under memory/L1/")
        self.memory.location(actor, path)
        task = self.memory.task(actor.agent, path)
        if not task or not task["checkpoint_turn"]:
            raise ValueError("Create the task definition first to establish its checkpoint")
        if arguments.get("expected_revision") not in (None, task["revision"]):
            raise ValueError("Task revision changed before review preparation")
        text, reason = arguments.get("proposed_text"), arguments.get("reason")
        if not isinstance(text, str) or not isinstance(reason, str) or not reason.strip():
            raise ValueError(
                "Supply the exact proposed text and why the change is being considered"
            )
        status = arguments.get("task_status") or task["status"]
        if status not in STATUSES:
            raise ValueError("Unknown task status")
        evidence = arguments.get("evidence") or []
        if not isinstance(evidence, list) or any(not isinstance(value, str) for value in evidence):
            raise ValueError("Evidence is a list of saved file/source/trace references")
        ident = "review_" + digest(job["id"].encode())[:24]
        existing = self.store.latest("task.review_requested", ident)
        if existing:
            plan = existing["data"]
            if plan["owner"] != actor.agent or plan["arguments"] != arguments:
                raise ValueError("Review operation changed identity or arguments")
        else:
            checkpoint = Checkpoints(self.store).turn(
                actor, task["checkpoint_turn"], include_response=True
            )
            accepted = self.memory.accepted(actor.agent)[path]
            original = self.store.read(accepted["data"]["source"]).decode()
            later = Checkpoints(self.store).later_instructions(actor, checkpoint, turn)
            answers = self.answer_evidence(actor, task["task_id"], turn)
            proposed = self.store.put(text, "text/markdown")
            branch = "branch_" + digest(("task-review:" + job["id"]).encode())[:24]
            assignment = (
                "Review a proposed task-definition transition from the context that defined it. "
                "Judge the user's actual goal as well as the written task; the original plan may need correction. "
                "Later authoritative instructions and new evidence can justify changes. Inspect saved evidence when useful. "
                "You cannot execute work or edit the board. Give the current owner a substantive assessment of what is satisfied, "
                "what remains unsupported, or why the proposed change is justified. Return your report in the final field to "
                + actor.scope
                + ", alongside finish_branch when your review is complete. No fixed verdict schema is required.\n\n"
                + f"Task: {path}\nDefinition revision: {task['revision']}\nCurrent status: {task['status']}\nProposed status: {status}\n\n"
                + "Current accepted definition:\n"
                + original
                + "\n\nReason for the proposed change:\n"
                + reason
                + "\n\nExact proposed definition:\n"
                + (text or "[clear this task file]")
                + ("\n\nLater instructions:\n" + later if later else "")
                + (
                    "\n\nSaved evidence/trace references (relative files belong to the current owner at "
                    + str(self.agents.path(actor))
                    + "):\n"
                    + "\n".join(evidence)
                    if evidence
                    else ""
                )
                + (
                    "\n\nExact answer evidence already known to the current owner for this task. "
                    "Delivery proves what was sent, not that the original goal is satisfied. "
                    "Assess the actual text and outstanding questions; source handles remain available "
                    "for a specific check. Do not spend turns locating an answer supplied here.\n"
                    + "\n\n".join(
                        f"Delivered message {item['message']}; receipt #{item['receipt']}:\n"
                        + self.store.read(item["body"]).decode()
                        for item in answers
                    )
                    if answers
                    else ""
                )
            )
            plan = {
                "owner": actor.agent,
                "task_id": task["task_id"],
                "path": path,
                "base_revision": task["revision"],
                "base_source": accepted["data"]["source"],
                "proposed_source": proposed,
                "task_status": status,
                "task_summary": arguments.get("task_summary"),
                "checkpoint_turn": checkpoint["id"],
                "original_checkpoint": task["original_checkpoint"],
                "seed": {
                    "request": checkpoint["request"],
                    "turn": checkpoint["id"],
                    "tools": checkpoint["tools"],
                    "scope": checkpoint["scope"],
                    "include_response": True,
                },
                "branch": branch,
                "origin": turn.get("origin"),
                "turn": turn["id"],
                "job": job["id"],
                "arguments": arguments,
                "assignment": self.store.put(assignment, "text/plain"),
                **({"answer_evidence": answers} if answers else {}),
            }
            existing = self.store.event(
                "task.review_requested", ident, plan, key="task-review:" + job["id"]
            )
        return self.start(actor, existing)

    def start(self, actor, existing):
        plan = existing["data"]
        ident = existing["subject"]
        branch = self.agents.fork(
            actor,
            plan["branch"],
            plan["seed"],
            f"Review {plan['path']} revision {plan['base_revision']} for its current owner",
            terra=False,
            checkpoint_turn=plan["checkpoint_turn"],
            include_response=True,
            checkpoint_forks=True,
            audit_depth=1,
            review_id=ident,
        )
        self.messages.deliver(
            actor.scope,
            branch.scope,
            self.store.read(plan["assignment"]).decode(),
            message_id="review-assignment-" + str(existing["seq"]),
            reply_to=actor.scope,
            metadata={"origin": plan["origin"], "review_id": ident, "task_id": plan["task_id"]},
        )
        return {
            "review_id": "rv" + str(existing["seq"]),
            "branch": branch.scope,
            "task": plan["task_id"],
            "base_revision": plan["base_revision"],
            "status": "reviewing",
            "instruction": "Continue independent work or park. After consuming the review, the current owner may apply the exact proposal with edit_file(review_id=...).",
        }

    def authorize(self, actor, review_id, path, current, proposed, status, summary=None):
        row = self.resolve(review_id)
        if not row or row["data"]["owner"] != actor.agent:
            raise PermissionError("Review belongs to another owner or does not exist")
        plan = row["data"]
        task = self.memory.task(actor.agent, path)
        if (
            path != plan["path"]
            or not task
            or task["revision"] != plan["base_revision"]
            or current != plan["base_source"]["sha256"]
        ):
            raise ValueError(
                "Task changed while this review was running; review its current revision"
            )
        if (
            digest(proposed.encode()) != plan["proposed_source"]["sha256"]
            or (status or task["status"]) != plan["task_status"]
        ):
            raise ValueError("Only the exact reviewed task proposal can be applied")
        if summary is not None and summary != plan["task_summary"]:
            raise ValueError("Task summary differs from the reviewed proposal")
        reports = self.reports(plan, consumed=True)
        if not reports:
            raise ValueError(
                "The current owner must receive and consume the review before applying it"
            )
        for update in self.store.events("message.prepared", after=row["seq"]):
            packet = update["data"]
            if (
                packet["recipient"] == actor.scope
                and packet["kind"] == "message"
                and packet["sender"] in self.agents.instruction_senders(actor)
                and packet["metadata"].get("origin", packet["id"])
                in {plan["origin"], plan["task_id"]}
                and self.store.by_key("message-delivered:" + packet["id"])
            ):
                raise ValueError("A newer relevant instruction arrived; refresh this review")
        return reports[-1]

    def reconcile(self):
        view = self.view()
        for row in list(view["plans"].values()):
            plan = row["data"]
            if self.reports(plan):
                continue
            # Recover an earlier v4.2 retirement that had no delivered assessment.
            # This requests a new final message, never replays a purchase/action.
            from .agents import Actor

            actor = Actor(plan["owner"], plan["branch"])
            retirement = self.store.latest("branch.retirement_requested", actor.scope)
            if retirement and self.agents.retired(actor):
                self.request_report(plan, retirement, retired=True)
            failed = [
                t
                for t in view["turns"].values()
                if t.get("scope") == plan["branch"] and t.get("status") == "blocked"
            ]
            if failed:
                ident = "review-failed-" + str(row["seq"])
                self.messages.deliver(
                    "system",
                    plan["owner"],
                    "Historical review rv"
                    + str(row["seq"])
                    + " did not return an assessment. Its original purchase/turn receipts are retained; no automatic retry was started.",
                    message_id=ident,
                    kind="tool_result",
                    metadata={"origin": plan["origin"], "review_id": row["subject"]},
                )

    def request_report(self, plan, retirement, *, retired=False):
        """Make a missing final-field assessment visible without manufacturing its text."""
        ident = "review-report-" + str(retirement["seq"])
        self.messages.deliver(
            "system",
            plan["branch"],
            "Your retirement was requested, but no substantive assessment was delivered to "
            + plan["owner"]
            + ". Put your review in the final message field, addressed to that owner. "
            "An explain_self note and finish_branch call do not send that assessment. "
            "Use your existing findings; do not repeat completed evidence reads merely to continue. "
            + (
                "This review branch was reactivated to recover the missing report; finish_branch can accompany the final message."
                if retired
                else "The retirement request remains pending and will settle after your report is delivered; you need not call finish_branch again."
            ),
            message_id=ident,
            kind="message" if retired else "tool_result",
            metadata={"origin": plan["origin"], "missing_review_report": retirement["key"]},
        )
