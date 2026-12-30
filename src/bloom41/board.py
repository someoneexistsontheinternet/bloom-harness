"""Owner-led investigations and worker-initiated historical consultation.

Journal events own card state. Markdown memory is a recoverable, Git-tracked
view of the lead's accepted definitions/decisions; reports remain messages.
"""

from .agents import Actor, Agents
from .checkpoints import Checkpoints
from .memory_files import MemoryFiles
from .messages import Messages, addressed
from .store import atomic, digest, encoded
from . import priorities

HEADER = "Investigation board update:\n"
DEFAULTS = {
    "create_task": {"expectations": "", "priority": "normal", "parents": None, "launch": True},
    "task_board": {"task_id": None, "owner": None},
    "consult_task": {"evidence": None, "checkpoint": "assignment"},
    "submit_task": {"consultation_id": None, "followups": None, "evidence": None},
    "update_task": {"reason": "", "question": None, "expectations": None, "priority": None},
}


class TaskBoard:
    def __init__(self, store, delivery=None):
        self.store, self.delivery = store, delivery
        self.agents, self.messages = Agents(store), Messages(store)

    def cards(self, owner):
        return self.store.current("board.task", owner=owner)

    def card(self, task_id, actor):
        row = self.store.latest("board.task", task_id)
        if not row or row["data"]["owner"] != actor.agent:
            raise PermissionError("This task belongs to another persistent owner")
        card = row["data"]
        if actor.branch and actor.scope != card.get("worker"):
            raise PermissionError("Only the assigned worker or current lead can change this task")
        return card

    def lead(self, actor):
        if actor.branch or self.agents.get(actor)["role"] not in ("astra", "sol"):
            raise PermissionError("The current persistent lead owns board decisions and new tasks")

    def save(self, card, key, **changes):
        data = {**card, **changes}
        self.store.event("board.task", data["id"], data, key=key)
        return data

    @staticmethod
    def seed(turn, include=True):
        return {
            "request": turn["request"],
            "turn": turn["id"],
            "tools": turn["tools"],
            "scope": turn["scope"],
            "include_response": include,
        }

    def definition(self, card):
        return (
            f"# {card['id']}: {card['title']}\n\n"
            f"Status: {card['status']}\nDefinition: {card['version']}\n"
            f"Priority: {priorities.label(card['priority'], card.get('priority_scale'))}\nOwner: {card['owner']}\n"
            f"Worker: {card.get('worker') or 'not launched'}\n"
            f"Origin: {card['origin']}\nParents: {', '.join(card['parents']) or 'none'}\n\n"
            f"## Question and purpose\n{card['question']}\n\n"
            f"## Expectations and useful tests\n{card['expectations']}\n\n"
            f"## Latest lead decision\n{card.get('decision', 'Investigation created')}\n"
        )

    def publish_definition(self, actor, job, card):
        """Called only after an authenticated lead create/update decision."""
        memory = MemoryFiles(self.store)
        path = f"memory/L1/board/{card['id']}.md"
        owner, directory, _, target = memory.location(actor, path)
        with memory.locked(owner):
            old = memory.accepted(owner).get(path)
            key = "board-memory:" + job["id"]
            source = self.store.put(self.definition(card), "text/markdown")
            record = self.store.by_key(key) or self.store.event(
                "memory.accepted",
                owner,
                {
                    "path": path,
                    "source": source,
                    "previous": old["data"]["source"]["sha256"] if old else None,
                    "approval_turn": job["turn"],
                    "approval_job": job["id"],
                    "editor": actor.scope,
                    "board_task": card["id"],
                    "task": {
                        "task_id": card["id"],
                        "owner": owner,
                        "path": path,
                        "status": "completed"
                        if card["status"] == "done"
                        else "cancelled"
                        if card["status"] == "cancelled"
                        else "active",
                        "original_prompts": [card["original_definition"]],
                        "summary": card["title"],
                        "checkpoint_turn": card["seed"]["turn"],
                        "original_checkpoint": card["original_checkpoint"],
                    },
                },
                key=key,
            )
            latest = memory.accepted(owner)[path]
            atomic(target, self.store.read(latest["data"]["source"]))
            memory.mirror(owner, directory)
        return record

    def create(self, actor, job, args, turn):
        self.lead(actor)
        prior = self.store.by_key("board-create:" + job["id"])
        state = self.store.latest("board.task", "task" + str(prior["seq"])) if prior else None
        if state:
            card = state["data"]
        else:
            if not args["title"].strip() or not args["question"].strip():
                raise ValueError("Give the investigation a title and a substantive question")
            parents = args.get("parents") or []
            for ident in parents:
                self.card(ident, actor)
            Checkpoints(self.store).turn(actor, turn["id"], include_response=True)
            source = self.store.put(
                args["question"] + "\n\n" + args["expectations"], "text/markdown"
            )
            reserved = self.store.event(
                "board.created",
                actor.scope,
                {"job": job["id"], "turn": turn["id"], "arguments": args},
                key="board-create:" + job["id"],
            )
            card = {
                "id": "task" + str(reserved["seq"]),
                "owner": actor.agent,
                "origin": turn["origin"],
                "title": args["title"],
                "question": args["question"],
                "expectations": args["expectations"],
                **priorities.fields(args["priority"], named=job.get("named_priorities", False)),
                "parents": list(dict.fromkeys(parents)),
                "version": 1,
                "status": "backlog",
                "seed": self.seed(turn),
                "original_checkpoint": turn["id"],
                "original_definition": source,
                "worker": None,
                "generation": 0,
                "recover_handoff": bool(turn.get("recover_board_handoff")),
            }
            self.save(card, "board-create-state:" + job["id"])
        if args["launch"]:
            card = self.start(actor, card, "board-start:" + job["id"])
        self.publish_definition(actor, job, card)
        return self.result(card)

    def result(self, card):
        return {
            **{k: card[k] for k in ("id", "title", "status", "version", "priority", "worker")},
            "priority_scale": card.get("priority_scale", priorities.LEGACY),
        }

    def start(self, actor, card, key):
        old = self.store.by_key(key)
        if old:
            card = old["data"]
        else:
            if card["worker"] and not self.agents.retired(Actor(actor.agent, card["worker"])):
                return card
            card = self.save(
                card,
                key,
                generation=card["generation"] + 1,
                worker="branch_" + digest(encoded([card["id"], card["generation"] + 1]))[:24],
                status="starting",
                submission=None,
            )
        branch = self.agents.fork(
            actor,
            card["worker"],
            card["seed"],
            card["question"],
            include_response=True,
            checkpoint_forks=True,
            task_id=card["id"],
        )
        self.messages.deliver(
            actor.scope,
            branch.scope,
            self.definition(card)
            + "\nInvestigate this card while the lead and other workers continue. Track candidate "
            "explanations, expectations, actual tests, contrary evidence and useful new leads in work/plan.md. "
            "Share useful preliminary findings immediately. Before submitting the completed work, use "
            "consult_task to ask an earlier perspective to assess your interpretation and coverage. "
            "Use checkpoint='assignment' for scope changes or checkpoint='start' to revisit your initial "
            "view. After consuming that assessment, submit_task carries your final-field report and "
            "the original assessment to the lead, with follow-up proposals. The lead decides acceptance "
            "and new investigations; negative or mixed findings are valid results. Do not silently "
            "drop a consequential lead or mistake an untested alternative for a rejected one.",
            message_id="board-assignment-" + card["id"] + "-" + str(card["generation"]),
            reply_to=actor.scope,
            metadata={"origin": card["origin"], "board_task": card["id"]},
        )
        if not self.store.by_key(key + ":delivered"):
            self.save(card, key + ":delivered", status="running")
        return self.store.latest("board.task", card["id"])["data"]

    def consult_row(self, ident):
        if not isinstance(ident, str) or not ident.startswith("consult") or not ident[7:].isdigit():
            raise ValueError("Use the consultation id returned by consult_task")
        row = self.store.db.execute(
            "SELECT * FROM events WHERE seq=? AND kind='board.consult_requested'", (int(ident[7:]),)
        ).fetchone()
        if not row:
            raise ValueError("Unknown consultation")
        return self.store.decode(row)

    def reports(self, plan, *, consumed=False):
        view = self.view()
        return [
            r
            for r in view["messages"].get(plan["branch"], [])
            if r["data"]["sender"] == plan["branch"]
            and r["data"]["recipient"] == plan["requester"]
            and r["data"]["kind"] == "message"
            and r["subject"] in view["delivered"]
            and (not consumed or r["subject"] in view["consumed"])
            and self.body(self.store.read(r["data"]["body"]).decode()).strip()
        ]

    def view(self):
        view = self.store.projections.setdefault(
            "board-receipts",
            {
                "through": 0,
                "messages": {},
                "delivered": set(),
                "consumed": set(),
                "prepared": {},
                "submitted": set(),
            },
        )
        for row in self.store.events(after=view["through"]):
            kind, data = row["kind"], row["data"]
            if kind == "message.prepared" and data["kind"] == "message":
                view["messages"].setdefault(data["sender"], []).append(row)
            elif kind == "message.delivered":
                view["delivered"].add(row["subject"])
            elif kind == "message.consumed":
                view["consumed"].add(row["subject"])
            elif kind == "board.submission_prepared":
                view["prepared"][data["job"]] = row
            elif kind == "board.submitted":
                view["submitted"].add(data["job"])
            view["through"] = row["seq"]
        return view

    @staticmethod
    def body(text):
        addressed(text)
        if text.startswith("---\n"):
            return text.split("\n---", 1)[1].lstrip("\n")
        return text

    async def consult(self, actor, job, args, turn):
        card = self.card(args["task_id"], actor)
        if card["status"] in ("done", "cancelled"):
            raise ValueError("This card is closed; the lead can revise or create a follow-up")
        if args["checkpoint"] not in ("assignment", "start") or not args["question"].strip():
            raise ValueError(
                "Choose assignment/start and state the interpretation or question to assess"
            )
        old = self.store.by_key("board-consult:" + job["id"])
        if not old:
            selected = Checkpoints(self.store).turn(
                actor, card["seed"]["turn"], include_response=True
            )
            include = True
            if args["checkpoint"] == "start":
                turns = self.store.current("turn.state", scope=card["worker"])
                if not turns:
                    raise ValueError("The assigned worker has not started")
                selected = Checkpoints(self.store).turn(actor, turns[0]["id"])
                include = False
            attachments = []
            for ref in args.get("evidence") or []:
                item = await self.delivery.attach_file(actor, job, {"path": ref, "reference": True})
                attachments.extend([item["id"], *item.get("related", [])])
            later = Checkpoints(self.store).later_instructions(actor, selected, turn)
            assignment = (
                "Consult an earlier perspective on this investigation. The original plan may be "
                "mistaken; later user directions and evidence can justify a change. Assess whether "
                "the actual observations meet the expectations, whether the tested scope matches "
                "the claim, and which alternatives or useful leads remain open. Explanations can "
                "coexist. Inspect the supplied evidence when needed. Give a substantive assessment, "
                "useful disagreement and suggested next checks; do not rewrite the board or perform "
                "a new research campaign. Return your assessment in the final field to "
                + actor.scope
                + ", with finish_branch when ready. An explanation note alone is not a report.\n\n"
                + self.definition(card)
                + "\n## Original question and expectations\n"
                + self.store.read(card["original_definition"]).decode()
                + "\n## Current investigator's question/view\n"
                + args["question"]
                + ("\n\n## Later directions\n" + later if later else "")
            )
            plan = {
                "task": card["id"],
                "version": card["version"],
                "owner": actor.agent,
                "requester": actor.scope,
                "origin": card["origin"],
                "anchor": args["checkpoint"],
                "seed": self.seed(selected, include),
                "turn": turn["id"],
                "job": job["id"],
                "branch": "branch_" + digest(("board-consult:" + job["id"]).encode())[:24],
                "assignment": self.store.put(assignment, "text/plain"),
                "attachments": attachments,
            }
            old = self.store.event(
                "board.consult_requested", actor.scope, plan, key="board-consult:" + job["id"]
            )
        plan, ident = old["data"], "consult" + str(old["seq"])
        branch = self.agents.fork(
            actor,
            plan["branch"],
            plan["seed"],
            f"Historical consultation for {plan['task']}",
            terra=False,
            checkpoint_turn=plan["seed"]["turn"],
            include_response=plan["seed"]["include_response"],
            checkpoint_forks=True,
            audit_depth=1,
            consultation_id=ident,
            task_id=plan["task"],
        )
        self.messages.deliver(
            actor.scope,
            branch.scope,
            self.store.read(plan["assignment"]).decode(),
            message_id="board-consult-assignment-" + str(old["seq"]),
            reply_to=actor.scope,
            attachments=[self.store.by_key(i)["data"] for i in plan["attachments"]],
            metadata={"origin": plan["origin"], "board_task": plan["task"], "consultation": ident},
        )
        return {
            "consultation_id": ident,
            "task_id": card["id"],
            "status": "consulting",
            "instruction": "Continue useful work or park; consume the assessment before submit_task.",
        }

    async def submit(self, actor, job, args, turn):
        card = self.card(args["task_id"], actor)
        if actor.scope != card["worker"]:
            raise PermissionError("Only this card's assigned worker submits its findings")
        old = self.store.by_key("board-submitted:" + job["id"])
        if old:
            return old["data"]
        if card["status"] in ("done", "cancelled"):
            raise ValueError(
                "The lead closed this task; send ordinary clarification or ask it to revise"
            )
        consultation = args.get("consultation_id")
        if not consultation:
            choices = [
                r
                for r in self.store.events("board.consult_requested", actor.scope)
                if r["data"]["task"] == card["id"]
                and r["data"]["version"] == card["version"]
                and self.reports(r["data"], consumed=True)
            ]
            if not choices:
                raise ValueError("Consume a historical assessment for this task revision first")
            consultation = "consult" + str(choices[-1]["seq"])
        plan = self.consult_row(consultation)["data"]
        if (plan["task"], plan["version"], plan["requester"]) != (
            card["id"],
            card["version"],
            actor.scope,
        ):
            raise ValueError("Consultation does not cover this worker and current task revision")
        reports = self.reports(plan, consumed=True)
        if not reports:
            raise ValueError("Consume the historical assessment before submitting; do not poll")
        text = self.store.read(turn["final"]).decode()
        if text.strip() and not self.body(text).strip():
            raise ValueError("An addressing header alone is not a report")
        followups = args.get("followups") or []
        if any(
            not isinstance(p, dict)
            or not isinstance(p.get("question"), str)
            or not p["question"].strip()
            for p in followups
        ):
            raise ValueError(
                "Each follow-up proposal needs a question; include purpose/expectations/priority when useful"
            )
        named = job.get("named_priorities", False)
        followups = priorities.proposals(followups, named=named)
        followup_scale = priorities.SCALE if named else priorities.LEGACY
        attachments = []
        report = reports[-1]
        links = []
        for original in report["data"].get("attachments", []):
            ref = "source:" + original["source"]["sha256"]
            item = await self.delivery.attach_file(actor, job, {"path": ref, "reference": True})
            attachments.extend([item["id"], *item.get("related", [])])
            links.append(ref)
        record = self.delivery.attachment(
            actor,
            job,
            "historical-assessment.md",
            report["data"]["body"],
            provenance={"message": report["subject"], "consultation": consultation},
            links=links,
        )
        attachments.append(record["id"])
        if followups:
            body = "# Proposed follow-up investigations\n\n" + "\n\n".join(
                "\n".join(
                    f"{k}: {priorities.label(v, followup_scale) if k == 'priority' else v}"
                    for k, v in p.items()
                )
                for p in followups
            )
            record = self.delivery.attachment(
                actor, job, "follow-up-proposals.md", self.store.put(body, "text/markdown")
            )
            attachments.append(record["id"])
        for ref in args.get("evidence") or []:
            item = await self.delivery.attach_file(
                actor,
                job,
                {"path": ref, "reference": True, "reading_view": "all"}
                if str(ref).startswith("r") and str(ref)[1:].isdigit()
                else {"path": ref},
            )
            attachments.extend([item["id"], *item.get("related", [])])
        data = {
            "task": card["id"],
            "version": card["version"],
            "worker": actor.scope,
            "consultation": consultation,
            "assessment": report["subject"],
            "message": "message_" + digest(encoded([turn["id"], card["owner"]]))[:24],
            "followups": followups,
            "followup_priority_scale": followup_scale,
            "turn": turn["id"],
            "job": job["id"],
            "body": turn["final"],
            "status": "submitted",
            "attention": False,
        }
        if not text.strip():
            self.store.event(
                "board.submission_pending",
                actor.scope,
                data,
                key="board-submission-pending:" + job["id"],
            )
            result = await self.delivery.publish_message(
                actor, job, {"recipient": card["owner"], "attachments": attachments}
            )
            return {
                **result,
                "task_id": card["id"],
                "consultation_id": consultation,
                "instruction": "The reviewed evidence and original assessment are prepared. "
                "Put your report directly in your next final response, without another submit_task "
                "or send_message call. Nothing has been sent yet.",
            }
        self.store.event(
            "board.submission_prepared",
            card["id"],
            data,
            key="board-submission-prepared:" + job["id"],
        )
        await self.delivery.publish_message(
            actor, job, {"recipient": card["owner"], "attachments": attachments}
        )
        return self.finish_submission(data)

    def prepare_forwarded_submission(self, actor, job, turn, drafts):
        """Bind a received pending submission to new authored prose before delivery."""
        pending = [
            r
            for draft in drafts
            if (r := self.store.by_key("board-submission-pending:" + draft["data"]["job"]))
        ]
        if not pending:
            return None
        if len(pending) != 1:
            raise ValueError("Multiple pending board submissions need an explicit submit_task")
        original = pending[0]["data"]
        card = self.card(original["task"], actor)
        if (
            card["worker"] != actor.scope
            or card["version"] != original["version"]
            or card["status"] in ("done", "cancelled", "submitted")
        ):
            raise ValueError("Pending submission no longer matches the active task revision")
        data = {
            **original,
            "job": job["id"],
            "turn": turn["id"],
            "body": turn["final"],
            "message": "message_" + digest(encoded([turn["id"], card["owner"]]))[:24],
            "prepared_by": original["job"],
        }
        self.store.event(
            "board.submission_prepared",
            card["id"],
            data,
            key="board-submission-prepared:" + job["id"],
        )
        return data

    def finish_submission(self, data):
        card = self.store.latest("board.task", data["task"])["data"]
        packet = self.store.by_key("message-prepare:" + data["message"])
        if not packet or not self.store.by_key("message-delivered:" + data["message"]):
            return None
        if (
            packet["data"]["body"] != data["body"]
            or packet["data"]["metadata"].get("sender_job") != data["job"]
        ):
            raise ValueError("Board submission does not match its original delivery receipt")
        stale = (
            card["version"] != data["version"]
            or card["worker"] != data["worker"]
            or card["status"] in ("done", "cancelled")
        )
        old = self.store.by_key("board-submitted:" + data["job"])
        data = old["data"] if old else {**data, "status": "stale" if stale else "submitted"}
        self.store.event("board.submitted", card["id"], data, key="board-submitted:" + data["job"])
        if not stale and not self.store.by_key("board-submit-state:" + data["job"]):
            self.save(
                card, "board-submit-state:" + data["job"], status="submitted", submission=data
            )
        elif stale and not self.store.by_key("board-submit-state:" + data["job"]):
            self.store.event(
                "board.submission_stale", card["id"], data, key="board-submit-state:" + data["job"]
            )
        return data

    def reconcile(self):
        """Recover receipt-backed bookkeeping, never resend or repurchase."""
        view = self.view()
        for job, row in list(view["prepared"].items()):
            if job not in view["submitted"] or not self.store.by_key("board-submit-state:" + job):
                self.finish_submission(row["data"])

    def handoff_key(self, card):
        return f"{card['id']}:{card['version']}:{card['generation']}"

    def recover_handoff(self, card):
        """An idle reporter gets one completion check, then its lead gets the decision."""
        if not card.get("recover_handoff") or not card["worker"]:
            return
        key = self.handoff_key(card)
        if card["status"] == "submitted":
            submission = card.get("submission")
            if (
                not submission
                or not self.store.by_key("message-consumed:" + submission["message"])
                or self.store.by_key("board-decision-check:" + key)
            ):
                return
            ident = "board-decision-" + digest(key.encode())[:24]
            self.messages.deliver(
                "system",
                card["owner"],
                f"You consumed the reviewed submission for {card['id']}, but its board decision is still pending. "
                "Use update_task to accept the scoped result, revise the question, or cancel with a reason; "
                "discuss any genuine remaining work with the worker. Do not repeat verified research just for bookkeeping. "
                "This one decision check does not accept the findings on your behalf.",
                message_id=ident,
                kind="tool_result",
                metadata={"origin": card["origin"], "urgent": True, "board_handoff": card["id"]},
            )
            self.store.event(
                "board.decision_check",
                card["id"],
                {"message": ident, "submission": submission["message"]},
                key="board-decision-check:" + key,
            )
            return
        if card["status"] != "running" or self.store.by_key("board-handoff-escalated:" + key):
            return
        reports = self.reports({"branch": card["worker"], "requester": card["owner"]})
        if not reports:
            return  # A genuinely empty park is not evidence of a missing report.
        consultations = [
            r["data"]
            for r in self.store.events("board.consult_requested", card["worker"])
            if r["data"]["task"] == card["id"] and r["data"]["version"] == card["version"]
        ]
        if any(not self.reports(plan, consumed=True) for plan in consultations):
            return  # Actual pending assessment delivery is a future wake-up.
        check = self.store.by_key("board-handoff-check:" + key)
        if not check:
            ident = "board-handoff-" + digest(key.encode())[:24]
            self.messages.deliver(
                "system",
                card["worker"],
                f"You delivered a report for {card['id']}, but the card is still running and you have no work in flight. "
                "An ordinary message does not submit the card. If this scoped investigation is ready, "
                "consume its historical assessment and call submit_task with your report in the same final response. "
                "If review is still needed, use consult_task. Otherwise tell the lead the concrete remaining work "
                "or blocker and continue useful work. Do not repeat completed research just to close the card. "
                "This is one completion check, not an instruction to declare the task done.",
                message_id=ident,
                kind="tool_result",
                metadata={"origin": card["origin"], "urgent": True, "board_handoff": card["id"]},
            )
            self.store.event(
                "board.handoff_check",
                card["id"],
                {"message": ident, "worker": card["worker"], "report": reports[-1]["subject"]},
                key="board-handoff-check:" + key,
            )
        elif self.store.by_key("message-consumed:" + check["data"]["message"]):
            ident = "board-handoff-lead-" + digest(key.encode())[:24]
            self.messages.deliver(
                "system",
                card["owner"],
                f"{card['id']} remains running after its idle worker consumed a completion check. "
                f"The worker {card['worker']} delivered useful ordinary findings but has no reviewed submission. "
                "Decide the remaining work with the worker, request its submit_task handoff, revise the card, "
                "or cancel it with a reason. Do not treat an ordinary report as an accepted card. "
                "No automatic completion or repeated wake-up loop has been scheduled.",
                message_id=ident,
                kind="tool_result",
                metadata={"origin": card["origin"], "urgent": True, "board_handoff": card["id"]},
            )
            self.store.event(
                "board.handoff_escalated",
                card["id"],
                {"message": ident, "worker": card["worker"], "version": card["version"]},
                key="board-handoff-escalated:" + key,
            )

    def incomplete_handoffs(self):
        return [
            {k: c[k] for k in ("id", "owner", "origin", "worker", "status")}
            for c in self.store.current("board.task")
            if (
                c["status"] == "running"
                and self.store.by_key("board-handoff-escalated:" + self.handoff_key(c))
                or c["status"] == "submitted"
                and (check := self.store.by_key("board-decision-check:" + self.handoff_key(c)))
                and self.store.by_key("message-consumed:" + check["data"]["message"])
            )
        ]

    def update(self, actor, job, args, turn):
        self.lead(actor)
        card = self.card(args["task_id"], actor)
        prior = self.store.by_key("board-decision:" + job["id"])
        if prior:
            return self.result(self.store.latest("board.task", card["id"])["data"])
        action = args["operation"]
        if action not in ("start", "prioritize", "accept", "revise", "defer", "cancel"):
            raise ValueError("Choose start, prioritize, accept, revise, defer or cancel")
        if action == "start" and card["status"] in ("done", "cancelled"):
            raise ValueError("Revise a closed card or create a linked follow-up before starting")
        if action != "start" and not args["reason"].strip():
            raise ValueError("Explain the lead's decision")
        if action == "accept":
            submission = card.get("submission")
            if (
                not submission
                or submission["version"] != card["version"]
                or not self.store.by_key("message-consumed:" + submission["message"])
            ):
                raise ValueError(
                    "Read the submitted report and its historical assessment before accepting"
                )
        if action == "revise" and not (args.get("question") or args.get("expectations")):
            raise ValueError("A revision needs the new question or expectations")
        if (
            action == "defer"
            and card["worker"]
            and not self.agents.retired(Actor(actor.agent, card["worker"]))
        ):
            raise ValueError(
                "Defer a backlog card; message a running worker rather than silently pausing it"
            )
        changes = {"decision": args["reason"] or "Launch ready investigation"}
        if args.get("priority") is not None:
            changes.update(
                priorities.fields(args["priority"], named=job.get("named_priorities", False))
            )
        if action == "revise":
            active = card["worker"] and not self.agents.retired(Actor(actor.agent, card["worker"]))
            changes.update(
                version=card["version"] + 1,
                seed=self.seed(turn),
                status="running" if active else "backlog",
                submission=None,
            )
            for key in ("question", "expectations"):
                if args.get(key) is not None:
                    changes[key] = args[key]
        if action in ("accept", "cancel", "defer"):
            changes["status"] = {"accept": "done", "cancel": "cancelled", "defer": "backlog"}[
                action
            ]
        card = self.save(card, "board-decision-state:" + job["id"], **changes)
        if action == "start" or action == "revise" and card["worker"] and not active:
            card = self.start(actor, card, "board-start:" + job["id"])
        self.store.event(
            "board.decided",
            card["id"],
            {
                "action": action,
                "reason": changes["decision"],
                "version": card["version"],
                "turn": turn["id"],
            },
            key="board-decision:" + job["id"],
        )
        self.publish_definition(actor, job, card)
        if card["worker"] and action == "accept":
            self.store.event(
                "branch.retirement_requested",
                card["worker"],
                {"owner": actor.agent, "turn": turn["id"], "reason": "Lead accepted " + card["id"]},
                key="board-accepted-retire:" + job["id"],
            )
        if (
            card["worker"]
            and action in ("revise", "cancel")
            and not self.agents.retired(Actor(actor.agent, card["worker"]))
        ):
            self.messages.deliver(
                actor.scope,
                card["worker"],
                self.definition(card)
                + (
                    "\nThe lead accepted/closed this investigation. Finish remaining deliveries and retire with finish_branch."
                    if action in ("accept", "cancel")
                    else "\nThe current lead revised your assignment. Use the new revision for subsequent consultation/submission; completed evidence remains reusable."
                ),
                message_id="board-decision-message-" + job["id"],
                metadata={"origin": card["origin"], "board_task": card["id"], "urgent": True},
            )
        return self.result(card)

    def render(self, owner, *, origin=None, task_id=None):
        cards = [
            c
            for c in self.cards(owner)
            if (not origin or c["origin"] == origin) and (not task_id or c["id"] == task_id)
        ]
        cards.sort(key=priorities.order)
        lines = [HEADER.rstrip(), priorities.GUIDE, "id | status | priority | revision | question"]
        if any(c.get("priority_scale") != priorities.SCALE for c in cards):
            lines.insert(
                2,
                "Legacy integer scores follow named priorities as a separate group; their original larger-first order is retained without assigning a named level.",
            )
        for c in cards:
            lines.append(
                f"{c['id']} | {c['status']} | {priorities.label(c['priority'], c.get('priority_scale'))} | {c['version']} | {c['title']}"
            )
            if task_id:
                lines.extend(
                    [
                        self.definition(c),
                        "Submission: " + str((c.get("submission") or {}).get("message", "none")),
                    ]
                )
        return "\n".join(lines)

    def open_work(self, origin, owners):
        """Operational records only; no private owner memory or source-body expansion."""
        lines = ["Answer publication leaves these questions and their ownership unchanged."]
        cards = [
            card
            for owner in owners
            for card in self.cards(owner)
            if card["origin"] == origin and card["status"] not in ("done", "cancelled")
        ]
        for card in sorted(cards, key=priorities.order):
            worker = card.get("worker")
            turns = self.store.current("turn.state", scope=worker) if worker else []
            jobs = self.store.current("job.state", branch=worker) if worker else []
            execution = (
                "not launched"
                if not worker
                else "blocked; needs attention"
                if any(t["status"] == "blocked" for t in turns)
                or any(j["status"] == "uncertain" for j in jobs)
                else "pending operations"
                if any(t["status"] in ("prepared", "responded") for t in turns)
                or any(
                    j["status"] in ("prepared", "running", "launching", "cancelling") for j in jobs
                )
                else "input awaiting worker"
                if self.messages.pending(worker)
                else "no active work recorded"
            )
            lines.extend(
                [
                    f"\n{card['id']} | owner {card['owner']} | card {card['status']} | {execution}",
                    "Worker: " + (worker or "none"),
                    "Question: " + card["question"],
                    "Useful test / expected return: " + card["expectations"],
                    "Lead decision: " + card.get("decision", "Investigation created"),
                ]
            )
        if not cards:
            lines.append(
                "No open specialist cards are recorded. This alone does not establish that every material question was investigated."
            )
        lines.append(
            "Use task_board(owner=...) for detail and ordinary messages to the responsible lead. A backlog card or idle worker is not evidence of background execution."
        )
        return "\n".join(lines)

    def context_updates(self, actor, items, origin=None):
        branch = self.store.latest("branch.created", actor.branch) if actor.branch else None
        if self.agents.get(actor)["role"] not in ("astra", "sol") or (
            branch and branch["data"].get("audit_depth")
        ):
            return []
        if not self.cards(actor.agent):
            return []
        text = self.render(
            actor.agent, origin=origin, task_id=branch["data"].get("task_id") if branch else None
        )
        previous = next(
            (
                i["content"]
                for i in reversed(items)
                if i.get("role") == "developer"
                and isinstance(i.get("content"), str)
                and i["content"].startswith(HEADER)
            ),
            None,
        )
        return [] if text == previous else [{"role": "developer", "content": text}]

    def retirement_ready(self, actor, branch, requested):
        ident = branch.get("consultation_id")
        origin = None
        if ident:
            plan = self.consult_row(ident)["data"]
            origin = plan["origin"]
            if self.reports(plan):
                return True
            text = (
                "Your consultation has no delivered assessment. Put it in your final field addressed to "
                + plan["requester"]
                + ". Your finish_branch request remains pending; reuse the evidence already read."
            )
        elif branch.get("task_id"):
            card = self.store.latest("board.task", branch["task_id"])["data"]
            origin = card["origin"]
            if card["worker"] != actor.scope:
                return True
            if card["status"] in ("done", "cancelled", "submitted"):
                return True
            text = "Your investigation has no reviewed submission. Consult the earlier task perspective, consume its assessment, then submit_task with your report in the final field. Preliminary messages do not close the card. Ask your lead if the assignment should change."
        elif branch.get("report_expected"):
            plan = {"branch": actor.scope, "requester": branch["parent_scope"]}
            if self.reports(plan):
                return True
            turn = self.store.latest("turn.state", requested["data"]["turn"])
            origin = (turn or {}).get("data", {}).get("origin")
            text = (
                "Your historical check has no delivered assessment. Put the assessment in your final response addressed to "
                + branch["parent_scope"]
                + ". The finish_branch request remains pending; reuse the evidence already read. A tool note alone is not a report."
            )
        else:
            return True
        self.messages.deliver(
            "system",
            actor.scope,
            text,
            message_id="board-finish-repair-" + str(requested["seq"]),
            kind="tool_result",
            metadata={
                "origin": origin,
                "board_repair": True,
                **({"urgent": True} if branch.get("report_expected") else {}),
            },
        )
        return False
