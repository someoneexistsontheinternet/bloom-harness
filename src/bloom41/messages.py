"""Complete addressed text packages, published once and consumed independently."""

import json
import mimetypes
import os
from pathlib import Path
import shutil
import uuid
import yaml

from .agents import Actor, Agents
from .store import atomic, digest, encoded, identifier, sync_directory
from .references import citation_view
from .outbox import Outbox


def addressed(text):
    """Read optional YAML front matter; preserve the entire original body verbatim."""
    metadata = {}
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
        if end is None:
            raise ValueError("Unclosed message addressing header")
        metadata = yaml.safe_load("\n".join(lines[1:end])) or {}
        if not isinstance(metadata, dict):
            raise ValueError("Message addressing must be a mapping")
    target = metadata.get("target")
    if target is not None and not isinstance(target, str):
        raise ValueError("Message target must be text")
    return target, metadata


def supersession(value):
    """An explicit cancellation scope; urgency is a separate attention request."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"turns", "tasks", "reason"}:
        raise ValueError("supersedes requires turns/tasks lists and a reason")
    scopes = {}
    for field in ("turns", "tasks"):
        items = value.get(field, [])
        if not isinstance(items, list) or any(not isinstance(i, str) for i in items):
            raise ValueError("supersedes scopes must be lists of recorded IDs")
        scopes[field] = list(dict.fromkeys(identifier(i) for i in items))
    reason = value.get("reason")
    if not any(scopes.values()) or not isinstance(reason, str) or not reason.strip():
        raise ValueError("supersedes needs at least one scope and a nonempty reason")
    return {**scopes, "reason": reason}


class Messages:
    def __init__(self, store):
        self.store = store
        self.agents = Agents(store)

    def inbox(self, recipient):
        recipient = self.canonical(recipient)
        if recipient == "user":
            return self.store.root / "workspace/user/inbox"
        actor = self.resolve(recipient)
        return self.agents.path(actor) / "inbox"

    def canonical(self, recipient):
        """Resolve exact identities first, then unambiguous spelling/case aliases."""
        if isinstance(recipient, Actor):
            self.agents.get(recipient)
            return recipient.scope
        recipient = identifier(recipient.strip() if isinstance(recipient, str) else recipient)
        known = {
            "user",
            *[a["id"] for a in self.agents.all()],
            *[r["subject"] for r in self.store.events("branch.created")],
        }
        if recipient in known:
            return recipient
        matches = [name for name in known if name.casefold() == recipient.casefold()]
        if len(matches) > 1:
            raise ValueError("Ambiguous recipient; use the exact recorded identity")
        return matches[0] if matches else recipient

    def resolve(self, recipient):
        if isinstance(recipient, Actor):
            self.agents.get(recipient)
            return recipient
        recipient = self.canonical(recipient)
        branch = self.store.latest("branch.created", recipient)
        actor = Actor(branch["data"]["owner"], recipient) if branch else Actor(recipient)
        self.agents.get(actor)
        return actor

    def deliver(
        self,
        sender,
        recipient,
        text,
        *,
        message_id,
        attachments=(),
        kind="message",
        reply_to=None,
        metadata=None,
    ):
        identifier(message_id)
        recipient = self.canonical(recipient)
        metadata = dict(metadata or {})
        control = supersession(metadata.get("supersedes"))
        if control:
            actor = self.resolve(recipient)
            if sender not in self.agents.instruction_senders(actor):
                raise PermissionError("Only the user or this recipient's owner may supersede work")
            for ident in control["turns"]:
                turn = self.store.latest("turn.state", ident)
                if not turn or turn["data"]["scope"] != actor.scope:
                    raise ValueError("Superseded turn must belong to the recipient")
            for ident in control["tasks"]:
                if not self.store.by_key("message-prepare:" + ident):
                    raise ValueError("Superseded task must identify a recorded origin message")
            metadata["supersedes"] = control
        target = self.inbox(recipient)
        target.mkdir(parents=True, exist_ok=True)
        body = self.store.put(text, "text/plain")
        items = []
        for n, item in enumerate(attachments):
            ref = item["source"]
            self.store.read(ref)
            filename = Path(item.get("name", "attachment-" + str(n))).name
            if filename in ("", ".", ".."):
                raise ValueError("Invalid attachment name")
            name = f"{n:03d}-" + filename
            items.append(
                {
                    **item,
                    "name": name,
                    "media": item.get("media") or mimetypes.guess_type(filename)[0] or ref["media"],
                }
            )
        package = {
            "id": message_id,
            "sender": sender,
            "recipient": recipient if isinstance(recipient, str) else recipient.scope,
            "kind": kind,
            "reply_to": reply_to,
            "body": body,
            "attachments": items,
            "metadata": metadata or {},
        }
        intent = self.store.event(
            "message.prepared", message_id, package, key="message-prepare:" + message_id
        )
        destination = target / message_id
        if destination.exists():
            if json.loads((destination / "provenance.json").read_bytes()) != package:
                raise ValueError("Existing message package differs from delivery intent")
            if digest((destination / "message.txt").read_bytes()) != body["sha256"]:
                raise ValueError("Delivered message was modified")
            for item in items:
                if (
                    digest((destination / "attachments" / item["name"]).read_bytes())
                    != item["source"]["sha256"]
                ):
                    raise ValueError("Delivered attachment was modified")
        else:
            staged = target / (".pending-" + uuid.uuid4().hex)
            try:
                staged.mkdir()
                atomic(staged / "message.txt", self.store.read(body))
                for item in items:
                    atomic(staged / "attachments" / item["name"], self.store.read(item["source"]))
                atomic(staged / "provenance.json", encoded(package))
                os.rename(staged, destination)
                sync_directory(target)
            finally:
                if staged.exists():
                    shutil.rmtree(staged)
        for item in items:
            self.store.expose(item["source"], target.parent, links=item.get("links", []))
        rendered, citations = citation_view(self.store, text, items)
        atomic(destination / "message.view.md", rendered.encode())
        atomic(destination / "citations.json", encoded(citations))
        receipt = self.store.event(
            "message.delivered",
            message_id,
            {"intent": intent["key"], "recipient": package["recipient"]},
            key="message-delivered:" + message_id,
        )
        branch = self.store.latest("branch.created", package["recipient"])
        if branch and kind == "message":
            actor = Actor(branch["data"]["owner"], branch["subject"])
            retired = self.store.latest("branch.retired", actor.scope)
            if self.agents.retired(actor) and receipt["seq"] > retired["seq"]:
                self.store.event(
                    "branch.reactivated",
                    actor.scope,
                    {"owner": actor.agent, "message": message_id},
                    key="branch-reactivated:" + message_id,
                )
        self.finish_drafts(package)
        if metadata.get("sender_job"):
            Outbox(self.store).materialize(metadata["sender_job"])
        return {
            "id": message_id,
            "recipient": package["recipient"],
            "status": "delivered",
            "receipt": receipt["key"],
        }

    def display(self, package):
        return citation_view(
            self.store, self.store.read(package["body"]).decode(), package["attachments"]
        )[0]

    def pending(self, recipient):
        target = self.inbox(recipient)
        result = []
        for path in sorted(target.glob("*/provenance.json")):
            if path.parent.name.startswith("."):
                continue
            package = json.loads(path.read_bytes())
            if self.store.by_key("message-consumed:" + package["id"]):
                continue
            if self.store.by_key("message-filed:" + package["id"]):
                continue
            if digest((path.parent / "message.txt").read_bytes()) != package["body"]["sha256"]:
                raise ValueError("Inbox message differs from its original")
            result.append(package)
        return sorted(result, key=lambda p: self.store.by_key("message-prepare:" + p["id"])["seq"])

    def consume(self, packages, turn):
        for package in packages:
            self.store.event(
                "message.consumed",
                package["id"],
                {"turn": turn},
                key="message-consumed:" + package["id"],
            )

    def file(self, packages, reason):
        for package in packages:
            self.store.event(
                "message.filed",
                package["id"],
                {"reason": reason},
                key="message-filed:" + package["id"],
            )

    def finish_drafts(self, package):
        if package["metadata"].get("approved_answer"):
            self.store.event(
                "answer.published",
                package["metadata"]["origin"],
                {
                    "draft": package["metadata"]["approved_answer"],
                    "message": package["id"],
                    "turn": package["metadata"]["turn"],
                    "assessment": package["metadata"]["assessment"],
                },
                key="answer-published-turn:" + package["metadata"]["turn"],
            )
        for job in package["metadata"].get("draft_jobs", []):
            self.store.event(
                "message.draft_used",
                package["sender"],
                {"message": package["id"]},
                key="draft-used:" + job,
            )
            Outbox(self.store).materialize_preparation(job)
        for job in package["metadata"].get("redirected_drafts", []):
            self.store.event(
                "message.draft_redirected",
                package["sender"],
                {"message": package["id"], "recipient": package["recipient"]},
                key="draft-redirected:" + job,
            )
            Outbox(self.store).materialize_preparation(job)

    def finish(self, package):
        """Materialize the exact prepared package, without observing new state."""
        return self.deliver(
            package["sender"],
            package["recipient"],
            self.store.read(package["body"]).decode(),
            message_id=package["id"],
            attachments=[{**a, "name": a["name"].split("-", 1)[1]} for a in package["attachments"]],
            kind=package["kind"],
            reply_to=package["reply_to"],
            metadata=package["metadata"],
        )

    def recover(self):
        for row in self.store.events("message.prepared"):
            if self.store.by_key("message-delivered:" + row["subject"]):
                self.finish_drafts(row["data"])
                for item in row["data"]["attachments"]:
                    self.store.expose(
                        item["source"],
                        self.inbox(row["data"]["recipient"]).parent,
                        links=item.get("links", []),
                    )
                continue
            self.finish(row["data"])
