"""Authenticated message primitives. Preparation strategy lives in send_message.py."""

import mimetypes
import json
from pathlib import Path
import re

from .agents import Actor, Agents
from .evidence import SearchResult
from .evidence_view import enabled
from .messages import Messages
from .references import MENTION
from . import reports
from .store import atomic, digest, encoded, identifier
from .tool import resolve_path
from .outbox import Outbox
from .answer_reviews import AnswerReviews


class Delivery:
    def __init__(self, store, jobs):
        self.store = store
        self.jobs = jobs
        self.agents = Agents(store)
        self.messages = Messages(store)
        self.answer_reviews = AnswerReviews(store)

    def handlers(self):
        return {
            name: getattr(self, name)
            for name in (
                "message_body",
                "attach_file",
                "attach_value",
                "publish_message",
                "publish_answer",
                "publish_result",
            )
        }

    def turn(self, actor, job):
        row = self.store.latest("turn.state", job.get("turn"))
        if not row or row["data"]["scope"] != actor.scope:
            raise PermissionError("Message content must belong to this sender's recorded response")
        return row["data"]

    async def message_body(self, actor, job, args):
        turn = self.turn(actor, job)
        return {"text": self.store.read(turn["final"]).decode(), "turn": turn["id"]}

    async def publish_result(self, actor, job, args):
        key = identifier(args["key"])
        notify = args.get("notify", True)
        if type(notify) is not bool:
            raise ValueError("notify must be a boolean")
        ident = "progress_" + digest(encoded([job["id"], key]))[:24]
        value = self.jobs.clean(args["value"])
        # Freeze file revisions before publication intent, so recovery cannot
        # silently attach later bytes from a mutable working path.
        record = await self.attach_value(actor, job, {"name": ident + ".json", "value": value})
        self.store.event(
            "job.progress",
            job["id"],
            {
                "id": ident,
                "key": key,
                "value": self.store.put(value),
                **({"notify": False} if not notify else {}),
            },
            key="job-progress:" + ident,
        )
        old = self.store.by_key("job-progress-delivered:" + ident)
        if old:
            return old["data"]
        # Nested message preparation belongs to its enclosing package. It must
        # not buy an owner turn for each preparatory child result.
        publish = job["wake"] and not job.get("parent")
        if publish:
            attachments = [
                self.store.by_key(i)["data"] for i in [record["id"], *record.get("related", [])]
            ]
            turn = self.store.latest("turn.state", job.get("turn"))
            turn = turn["data"] if turn else {}
            self.messages.deliver(
                "tool:" + job["name"],
                actor.scope,
                f"{job['name']} partial evidence; still running; job {job['id']}.",
                message_id=ident,
                attachments=attachments,
                kind="tool_result",
                metadata={
                    "job": job["id"],
                    "partial": True,
                    **({"attention": False} if not notify else {}),
                    "origin": turn.get("origin"),
                    "context_request": turn.get("context_request"),
                },
            )
        result = {
            "id": ident,
            "woke": bool(publish and notify),
            "status": "published" if publish else "recorded",
        }
        self.store.event(
            "job.progress_delivered", job["id"], result, key="job-progress-delivered:" + ident
        )
        return result

    async def recover_progress(self):
        for row in self.store.events("job.progress"):
            data = row["data"]
            if not self.store.by_key("job-progress-delivered:" + data["id"]):
                job = self.jobs.get(row["subject"])
                await self.publish_result(
                    self.jobs.actor(job),
                    job,
                    {
                        "key": data["key"],
                        "value": self.store.json(data["value"]),
                        "notify": data.get("notify", True),
                    },
                )

    def path(self, actor, value):
        return resolve_path(
            self.agents.path(actor),
            value,
            read_roots=self.agents.read_roots(actor),
            shared=self.store.root / "workspace/shared",
            memory=self.agents.path(actor.agent) / "memory",
        )

    def attachment(
        self,
        actor,
        job,
        name,
        source,
        *,
        expose="inline",
        provenance=None,
        links=(),
        preview=None,
        reading_view=None,
    ):
        provenance = provenance or {"job": job["id"]}
        links = list(links)
        # One streaming job can expose equal bytes from different source paths.
        # Their immutable provenance must not collide under the same filename.
        ident = (
            "attachment_"
            + digest(
                encoded(
                    [
                        job["id"],
                        name,
                        source,
                        expose,
                        provenance,
                        links,
                        preview,
                        *([reading_view] if reading_view else []),
                    ]
                )
            )[:24]
        )
        data = {
            "id": ident,
            "job": job["id"],
            "name": Path(name).name,
            "source": source,
            "media": source["media"],
            "expose": expose,
            "provenance": provenance,
            "source_id": "source:" + source["sha256"],
            "links": links,
            **({"preview": preview} if preview else {}),
            **({"reading_view": reading_view} if reading_view else {}),
        }
        self.store.event("attachment.prepared", actor.scope, data, key=ident)
        self.store.expose(source, self.agents.path(actor), links=links)
        return data

    async def attach_file(self, actor, job, args, _trail=None):
        path = self.path(actor, args["path"])
        reference = args.get("reference", False)
        reading_view = args.get("reading_view")
        if reading_view is not None and reading_view not in ("all", "passages"):
            raise ValueError("A review reading selects all or passages")
        dependency = _trail is not None
        key = "file-attachment:" + digest(
            encoded(
                [
                    job["id"],
                    str(path),
                    reference,
                    *(["dependency"] if dependency else []),
                    *([reading_view] if reading_view else []),
                ]
            )
        )
        old = self.store.by_key(key)
        if old:
            return old["data"]
        raw = path.read_bytes()
        metadata = path.with_name(path.name + ".json")
        published = (
            json.loads(metadata.read_bytes())
            if path.parent.name == "sources"
            and re.fullmatch(r"[a-f0-9]{64}", path.name)
            and metadata.is_file()
            else {}
        )
        media = (
            published.get("media")
            or mimetypes.guess_type(path.name)[0]
            or "application/octet-stream"
        )
        source = self.store.put(raw, media)
        try:
            large = not media.startswith("image/") and len(raw.decode()) > 50_000
        except UnicodeError:
            large = False
        reading = SearchResult.maybe(raw) if media == "application/json" else None
        if reading_view and (not reading or dependency):
            raise ValueError("Explicit review content must be a selected completed reading")
        record = self.attachment(
            actor,
            job,
            path.name,
            source,
            expose="grant" if dependency else "reference" if large or reference else "inline",
            provenance={"path": str(path), "sha256": source["sha256"]},
            links=published.get("links", []),
            preview=reading.preview() if reading else None,
            reading_view=reading_view,
        )
        snapshot = self.store.expose(
            source, self.agents.path(actor), links=published.get("links", [])
        )
        trail = _trail if _trail is not None else set()
        trail.add(record["source_id"])
        related = []
        for link in published.get("links", []):
            if link in trail:
                continue
            child = await self.attach_file(actor, job, {"path": link, "reference": True}, trail)
            related.extend([child["id"], *child.get("related", [])])
        result = {
            "id": record["id"],
            "source_id": record["source_id"],
            "related": list(dict.fromkeys(related)),
            "snapshot_path": str(snapshot),
        }
        self.store.event("attachment.file", actor.scope, result, key=key)
        return result

    async def attach_value(self, actor, job, args):
        key = "value-attachment:" + digest(
            encoded([actor.scope, job["id"], args["name"], args["value"]])
        )
        old = self.store.by_key(key)
        if old:
            result = old["data"]
            # Extraction may still be queued. Reuse the frozen preparation, and
            # restore its derived local view if an owner edited or removed it.
            snapshot = Path(result["snapshot_path"])
            raw = self.store.read(result["source"])
            if not snapshot.exists() or snapshot.read_bytes() != raw:
                atomic(snapshot, raw)
            return result
        value = self.jobs.clean(args["value"])
        output = value.get("output", value) if isinstance(value, dict) else {}
        related = []
        if isinstance(output, dict):
            published = {}
            paths = list(output.get("files", [])) if isinstance(output.get("files"), list) else []
            if output.get("image_path"):
                paths.append(output["image_path"])
            for path in dict.fromkeys(paths):
                if isinstance(path, str):
                    attached = await self.attach_file(actor, job, {"path": path})
                    related.extend([attached["id"], *attached.get("related", [])])
                    published[path] = attached["source_id"]
            for path in dict.fromkeys(output.get("reference_files", [])):
                if isinstance(path, str):
                    attached = await self.attach_file(actor, job, {"path": path, "reference": True})
                    related.extend([attached["id"], *attached.get("related", [])])
                    published[path] = attached["source_id"]
            # The derived message view uses immutable references. The native
            # tool result remains unchanged in its job receipt. Include those
            # references in this view's hash so revised files get a new identity.
            for field in ("files", "reference_files"):
                if isinstance(output.get(field), list):
                    output[field] = [published.get(p, p) for p in output[field]]
            if output.get("image_path"):
                output["image_path"] = published.get(output["image_path"], output["image_path"])
        ref = self.store.put(value)
        large = len(encoded(value).decode()) > 50_000
        related = list(dict.fromkeys(related))
        links = ["source:" + self.store.by_key(i)["data"]["source"]["sha256"] for i in related]
        summary = output.get("summary") if isinstance(output, dict) else None
        record = self.attachment(
            actor,
            job,
            args["name"],
            ref,
            expose="reference" if large else "inline",
            links=links,
            preview=summary
            if large and isinstance(summary, str) and len(summary) <= 50_000
            else None,
        )
        snapshot = self.store.expose(ref, self.agents.path(actor), links=links)
        result = {
            **record,
            "related": related,
            "snapshot_path": str(snapshot),
        }
        self.store.event("attachment.value", actor.scope, result, key=key)
        return result

    async def publish_answer(self, actor, job, args):
        turn = self.turn(actor, job)
        if actor != Actor("astra"):
            raise PermissionError("Only the continuous coordinator can publish the agreed answer")
        ident = args["draft"]
        draft = self.answer_reviews.draft(ident)
        if draft["subject"] != turn.get("origin"):
            raise ValueError("The approved draft belongs to a different task")
        message_id = "final_" + ident
        prepared = self.store.by_key("message-prepare:" + message_id)
        if prepared:
            self.messages.finish(prepared["data"])
            return {"status": "delivered", "id": message_id, "draft": ident}
        draft, verdict = self.answer_reviews.publication(actor, turn, ident)
        # These bytes were authored in the proposal's final field. Publication
        # changes only routing, never asks a model to rewrite the reviewed body.
        text = (
            "---\ntarget: user\nkind: answer\n---\n"
            + self.store.read(draft["data"]["body"]).decode()
        )
        ref = self.store.put(text, "text/plain")
        Outbox(self.store).intend(
            actor, {**turn, "final": ref}, job["id"], "user", message=message_id
        )
        return self.messages.deliver(
            actor.scope,
            "user",
            text,
            message_id=message_id,
            attachments=draft["data"]["attachments"],
            reply_to=actor.scope,
            metadata={
                "turn": turn["id"],
                "origin": turn["origin"],
                "sender_job": job["id"],
                "answer": True,
                "approved_answer": ident,
                "authored_turn": draft["data"]["turn"],
                "assessment": verdict["data"]["message"],
            },
        )

    async def publish_message(self, actor, job, args):
        recipient = self.messages.canonical(args["recipient"])
        self.messages.inbox(recipient)
        turn = self.turn(actor, job)
        text = self.store.read(turn["final"]).decode()
        if turn.get("delivery_receipts") and text.strip():
            Outbox(self.store).intend(actor, turn, job["id"], recipient)
        message_id = "message_" + digest(encoded([turn["id"], recipient]))[:24]
        prepared = self.store.by_key("message-prepare:" + message_id)
        existing = self.store.by_key("message-delivered:" + message_id)
        if prepared:
            sent = prepared["data"]
            if sent["metadata"].get("sender_job") != job["id"]:
                raise ValueError("This response already sent a message to that recipient")
            if not existing:
                self.messages.finish(sent)
            self.messages.finish_drafts(sent)
            return {
                "id": message_id,
                "recipient": recipient,
                "status": "delivered",
                "receipt": "message-delivered:" + message_id,
            }
        attachments = list(args.get("attachments", []))
        for ident in attachments:
            row = self.store.by_key(ident)
            if not row or row["kind"] != "attachment.prepared" or row["subject"] != actor.scope:
                raise PermissionError("Attachment is outside the sender's prepared evidence")
        if not text.strip():
            if not self.store.by_key("draft:" + job["id"]):
                self.store.event(
                    "message.draft",
                    actor.scope,
                    {
                        "job": job["id"],
                        "recipient": recipient,
                        "attachments": attachments,
                        "turn": turn["id"],
                        "origin": turn.get("origin"),
                    },
                    key="draft:" + job["id"],
                )
            Outbox(self.store).materialize_preparation(job["id"])
            return {
                "status": "needs_final_message",
                "recipient": recipient,
                "draft": job["id"],
                "instruction": (
                    "Selected content is prepared. "
                    if attachments
                    else "No message was sent and no additional content was prepared. "
                )
                + f"Put the message directly in your final response, without another send_message call. Its pending destination is {recipient}; an explicit new target redirects it. Plain text and source citations need no preparation call. If there is nothing useful to say, an empty response parks.",
            }
        route = turn.get("message_routing", {})
        drafts = [
            r
            for r in self.store.events("message.draft", actor.scope)
            if r["data"]["recipient"] == recipient
            and not Outbox(self.store).preparation_closed(r["data"]["job"])
            and self.turn(actor, self.jobs.get(r["data"]["job"])).get("origin")
            == turn.get("origin")
            and (route.get("reason") != "pending-send" or r["data"]["job"] in route["repair_jobs"])
            and (
                not self.store.by_key("board-submission-pending:" + r["data"]["job"])
                or (
                    route.get("reason") == "pending-send"
                    and r["data"]["job"] in route["repair_jobs"]
                )
            )
        ]
        from .board import TaskBoard

        board = TaskBoard(self.store, self)
        submission = board.prepare_forwarded_submission(actor, job, turn, drafts)
        attachments = list(
            dict.fromkeys([*attachments, *(i for r in drafts for i in r["data"]["attachments"])])
        )
        items = [self.store.by_key(i)["data"] for i in attachments]
        # Short handles have the same meaning here as in tool arguments. Resolve
        # only through sender grants; paths/URLs and arbitrary hashes are not IDs.
        # Missing references never block prose.
        missing = []
        for source_id in dict.fromkeys(MENTION.findall(text)):
            try:
                selected = await self.attach_file(
                    actor, job, {"path": source_id, "reference": True}
                )
                for ident in [selected["id"], *selected.get("related", [])]:
                    if ident not in attachments:
                        attachments.append(ident)
                        items.append(self.store.by_key(ident)["data"])
            except (FileNotFoundError, PermissionError) as exc:
                missing.append({"source_id": source_id, "error": str(exc)})
        metadata = dict(turn.get("message_metadata", {}))
        metadata.update(
            self.answer_reviews.prepare(
                actor,
                turn,
                {**job, "message": message_id},
                recipient,
                text,
                items,
                args.get("findings_attachment"),
            )
        )
        branch = self.store.latest("branch.created", actor.branch) if actor.branch else None
        if job.get("name") == "submit_task":
            metadata.update(board_submission=job["arguments"]["task_id"], urgent=True)
        elif submission:
            metadata.update(board_submission=submission["task"], urgent=True)
        elif branch and branch["data"].get("consultation_id"):
            metadata.update(
                consultation=branch["data"]["consultation_id"],
                board_task=branch["data"].get("task_id"),
                urgent=True,
            )
        elif (
            branch
            and branch["data"].get("report_expected")
            and recipient == branch["data"]["parent_scope"]
        ):
            metadata.update(checkpoint_review=actor.scope, urgent=True)
        if recipient != "user":
            trace = reports.build(self.store, actor, turn, recipient, job["id"])
            branch = self.store.latest("branch.created", recipient)
            target = Actor(branch["data"]["owner"], recipient) if branch else Actor(recipient)
            if (
                enabled(self.store)
                and self.agents.get(actor)["role"] in ("astra", "sol")
                and self.agents.get(target)["role"] in ("astra", "sol")
            ):
                for ref in trace.get("used_readings", []):
                    try:
                        selected = await self.attach_file(
                            actor, job, {"path": ref, "reference": True, "reading_view": "all"}
                        )
                    except (FileNotFoundError, PermissionError) as exc:
                        missing.append({"source_id": ref, "error": str(exc)})
                        continue
                    for ident in [selected["id"], *selected.get("related", [])]:
                        if ident not in attachments:
                            attachments.append(ident)
                            items.append(self.store.by_key(ident)["data"])
                metadata["used_readings"] = trace.get("used_readings", [])
                for ref in trace.get("used_source_pages", []):
                    try:
                        selected = await self.attach_file(actor, job, {"path": ref})
                    except (FileNotFoundError, PermissionError) as exc:
                        missing.append({"source_id": ref, "error": str(exc)})
                        continue
                    for ident in [selected["id"], *selected.get("related", [])]:
                        if ident not in attachments:
                            attachments.append(ident)
                            item = self.store.by_key(ident)["data"]
                            items.append(
                                {**item, "source_view": True} if ident == selected["id"] else item
                            )
                metadata["used_source_pages"] = trace.get("used_source_pages", [])
            record = await self.attach_value(
                actor, job, {"name": "activity-timeline.json", "value": trace}
            )
            # A compact derived view accompanies the complete frozen timeline.
            # References in the timeline receive the usual explicit source grants.
            for ident in [record["id"], *record.get("related", [])]:
                if ident not in attachments:
                    attachments.append(ident)
                    item = self.store.by_key(ident)["data"]
                    if ident == record["id"]:
                        item = {**item, "expose": "reference", "preview": trace["summary"]}
                    else:
                        # The trail grants access to its complete evidence tree.
                        # Only the bounded trail view is automatic context; an
                        # explicitly selected/cited reading above keeps its view.
                        item = {**item, "expose": "grant"}
                    items.append(item)
            metadata["investigation_trace"] = record["source_id"]
            metadata["activity_trace"] = record["source_id"]
        if turn.get("message_kind") == "context" and metadata.get("context_for") != recipient:
            # An explicit addressed escalation goes to its named recipient;
            # another actor's original inbox inputs must not follow it implicitly.
            metadata.update(
                requested_for=metadata.get("context_for"),
                context_for=recipient,
                original_ids=[],
                supplemental=True,
            )
        result = self.messages.deliver(
            actor.scope,
            recipient,
            text,
            message_id=message_id,
            attachments=items,
            kind=turn.get("message_kind", "message"),
            reply_to=actor.scope,
            metadata={
                "turn": turn["id"],
                "origin": turn.get("origin"),
                "sender_job": job["id"],
                **({"draft_jobs": [r["data"]["job"] for r in drafts]} if drafts else {}),
                **(
                    {"redirected_drafts": route["redirect_drafts"]}
                    if route.get("redirect_drafts")
                    else {}
                ),
                **({"unavailable_sources": missing} if missing else {}),
                **metadata,
            },
        )
        if submission:
            board.finish_submission(submission)
        return result
