"""Readable memory and recent-task views; selection is explicit and needs no model call."""

import json

from .agents import Actor, Agents
from .memory_files import MemoryFiles
from .store import digest, encoded


class MemoryViews:
    def __init__(self, store):
        self.store, self.agents, self.files = store, Agents(store), MemoryFiles(store)

    def groups(self, actor):
        groups = {}
        for owner, name in ((actor.agent, "private"), ("shared", "shared")):
            catalog = self.files.catalog(owner)
            records = {r["relative"]: r for r in catalog}
            value = {leaf: records.get(leaf, {}).get("text", "") for leaf in ("L0.md", "L1.md")}
            for prefix, label in (
                ("entities/", "entities_index"),
                ("L2/", "L2_index"),
                ("L3/", "L3_index"),
            ):
                value[label] = [
                    {
                        "path": r["path"],
                        "title": r["title"],
                        "revision": r["revision"],
                        "scope": next(
                            (
                                line
                                for line in r["text"].splitlines()
                                if line.lower().startswith("scope:")
                            ),
                            "",
                        ),
                    }
                    for r in catalog
                    if r["relative"].startswith(prefix) and r["text"].strip()
                ]
            value["tasks_index"] = [
                {
                    "path": t["path"] or "task" + str(t["created_seq"]),
                    "title": t["summary"] or t["task_id"],
                    "status": t["status"],
                    "revision": t["revision"] or "",
                    "checkpoint": self.checkpoint(t["checkpoint_turn"]),
                }
                for t in self.store.task_rows(owner)
                if t["path"]
            ]
            groups[name] = value
        return groups

    def checkpoint(self, turn):
        row = self.store.traces.resolve_turn(turn) if turn else None
        return "t" + str(row["seq"]) if row else turn or ""

    @staticmethod
    def parts(groups):
        parts = {}
        for scope, records in groups.items():
            for name, value in records.items():
                if isinstance(value, str):
                    body = value
                else:
                    body = "\n".join(
                        "- "
                        + item.get("path", "")
                        + ": "
                        + item.get("title", item.get("path", ""))
                        + (" [" + item["status"] + "]" if item.get("status") else "")
                        + (" — " + item["scope"] if item.get("scope") else "")
                        + ("; checkpoint " + item["checkpoint"] if item.get("checkpoint") else "")
                        for item in value
                    )
                parts[scope + "/" + name] = body
        return parts

    def identity(self, actor, heading, groups):
        parts = self.parts(groups)
        blocks = ["### " + name + "\n" + body for name, body in parts.items() if body]
        content = (
            heading
            + "\nAccepted memory (Markdown; indexed notes remain retrievable):\n"
            + ("\n\n".join(blocks) or "No accepted notes yet.")
        )
        through = max(
            (
                r["seq"]
                for scope in (actor.agent, "shared")
                for r in self.files.accepted(scope).values()
            ),
            default=0,
        )
        key = "memory-render:" + digest(content.encode())
        if not self.store.by_key(key):
            self.store.event(
                "memory.rendered",
                actor.agent,
                {
                    "content": self.store.put(content, "text/markdown"),
                    "parts": self.store.put_payload(parts),
                    "through": through,
                },
                key=key,
            )
        return {"role": "developer", "content": content}

    def retained(self, actor, items):
        retained, through = {}, None
        legacy = "\nAccepted memory (L2 files remain retrievable):\n"
        heading = "Accepted memory update: "
        for item in items:
            content = item.get("content")
            if item.get("role") != "developer" or not isinstance(content, str):
                continue
            row = self.store.by_key("memory-render:" + digest(content.encode()))
            if row and row["subject"] == actor.agent:
                retained.update(self.store.json(row["data"]["parts"]))
                through = (
                    row["data"]["through"]
                    if through is None
                    else min(through, row["data"]["through"])
                )
            elif content.startswith("Identity: ") and legacy in content:
                retained.update(self.parts(json.loads(content.split(legacy, 1)[1])))
            elif content.startswith(heading):
                name, separator, body = content[len(heading) :].partition("\n")
                if separator:
                    retained[name] = body
        return retained, through

    def updates(self, actor, items):
        current = self.parts(self.groups(actor))
        retained, through = self.retained(actor, items)
        if through is None:
            snapshot = self.store.latest("context.snapshot", actor.scope)
            through = snapshot["seq"] if snapshot else 0
        for owner, group in ((actor.agent, "private"), ("shared", "shared")):
            for path, row in self.files.accepted(owner).items():
                relative = path.removeprefix("shared/memory/" if owner == "shared" else "memory/")
                name = group + "/" + relative
                if relative in ("L0.md", "L1.md"):
                    continue
                if row["seq"] > through or name in retained:
                    current[name] = self.store.read(row["data"]["source"]).decode()
        return [
            {"role": "developer", "content": "Accepted memory update: " + name + "\n" + text}
            for name, text in current.items()
            if text != retained.get(name, "")
        ]

    def source_text(self, source):
        try:
            return self.store.read(source).decode()
        except FileNotFoundError:
            return "[Original text is offline; reconnect its archived object store.]"

    def dialogue(self):
        view = self.store.projections.setdefault(
            "memory-dialogue",
            {
                "through": 0,
                "packets": {},
                "owners": {},
                "sources": {},
                "delivered": {},
                "consumed": {},
            },
        )
        for row in self.store.events(after=view["through"]):
            kind, p = row["kind"], row["data"]
            if kind == "message.prepared" and p["kind"] == "message":
                packet = {k: p[k] for k in ("id", "sender", "recipient", "kind", "body")}
                packet["metadata"] = {
                    k: p["metadata"][k] for k in ("origin", "answer", "turn") if k in p["metadata"]
                }
                view["packets"][p["id"]] = {
                    "seq": row["seq"],
                    "subject": row["subject"],
                    "data": packet,
                }
                for owner in {p["sender"], p["recipient"]}:
                    view["owners"].setdefault(owner, []).append(p["id"])
                view["sources"].setdefault(p["body"]["sha256"], set()).add(p["id"])
            elif kind == "message.delivered":
                view["delivered"][row["subject"]] = row["seq"]
            elif kind == "message.consumed":
                view["consumed"][row["subject"]] = row["seq"]
            view["through"] = row["seq"]
        return view

    def exchanges(self, owner, origin, *, through=None):
        view = self.dialogue()
        result = []
        for ident in view["owners"].get(owner, []):
            row = view["packets"][ident]
            if through is not None and row["seq"] > through:
                continue
            p = row["data"]
            if p["kind"] != "message" or owner not in (p["sender"], p["recipient"]):
                continue
            if p["sender"].startswith(("tool:", "terra-")):
                continue
            if (p["metadata"].get("origin") or p["id"]) != origin:
                continue
            if (
                p["id"] not in view["delivered"]
                or through is not None
                and view["delivered"][p["id"]] > through
            ):
                continue
            if p["recipient"] == owner and (
                p["id"] not in view["consumed"]
                or through is not None
                and view["consumed"][p["id"]] > through
            ):
                continue  # Pending input stays in the ordinary inbox, not a copied prefix.
            result.append(row)
        return result

    def render_task(self, owner, task, *, spine_turns=12, seen=None, through=None):
        seen = set() if seen is None else seen
        lines = [
            "## Task " + str(task["created_seq"]) + ": " + (task["summary"] or task["task_id"]),
            "Owner: " + owner + "; state: " + task["status"],
        ]
        for source in task["original_prompts"]:
            view = self.dialogue()
            originals = view["sources"].get(source["sha256"], set())
            if originals and not any(
                ident in view["consumed"]
                and (through is None or view["consumed"][ident] <= through)
                for ident in originals
            ):
                continue
            if source["sha256"] not in seen:
                lines.extend(["Original instruction:", self.source_text(source)])
                seen.add(source["sha256"])
        if task["path"]:
            revision = task.get("revision") or ""
            row = (
                self.store.db.execute(
                    "SELECT * FROM events WHERE seq=? AND kind='memory.accepted'",
                    (int(revision[1:]),),
                ).fetchone()
                if revision.startswith("v") and revision[1:].isdigit()
                else None
            )
            accepted = (
                self.store.decode(row) if row else self.files.accepted(owner).get(task["path"])
            )
            source = accepted["data"]["source"] if accepted else None
            if source and source["sha256"] not in seen:
                lines.extend(
                    [
                        "Working definition " + revision + " (" + task["path"] + "):",
                        self.source_text(source),
                    ]
                )
                seen.add(source["sha256"])
        exchanges = self.exchanges(owner, task["task_id"], through=through)
        selected = exchanges[-spine_turns:] if spine_turns else exchanges
        if len(exchanges) > len(selected):
            lines.append(
                str(len(exchanges) - len(selected))
                + " older exchanges remain in trace_search/trace_read."
            )
        for row in selected:
            p = row["data"]
            if p["body"]["sha256"] in seen:
                continue
            seen.add(p["body"]["sha256"])
            lines.extend(
                [
                    p["sender"] + " → " + p["recipient"] + " (m" + str(row["seq"]) + "):",
                    self.source_text(p["body"]),
                ]
            )
        turns = self.store.db.execute(
            "SELECT seq,scope,status FROM turn_nodes WHERE owner=? AND origin=? ORDER BY seq",
            (owner, task["task_id"]),
        ).fetchall()
        if through is not None:
            turns = [t for t in turns if t["seq"] <= through]
        if turns:
            selected_turns = turns[-spine_turns:] if spine_turns else turns
            lines.append(
                "Trace checkpoints: "
                + ", ".join(
                    "t" + str(t["seq"]) + " " + t["scope"] + " " + t["status"]
                    for t in selected_turns
                )
            )
        return "\n\n".join(lines)

    def recent_window(self, actor, *, tasks=5, spine_turns=12, superposed_tasks=()):
        rows = self.store.task_rows(actor.agent)
        rows = [t for t in rows if t["path"] or self.exchanges(actor.agent, t["task_id"])]
        active = [t for t in rows if t["path"] and t["status"] == "active"]
        selected = {
            t["task_id"]: t
            for t in [
                *rows[:tasks],
                *active,
                *[t for t in rows if t["task_id"] in superposed_tasks],
            ]
        }
        seen = set()
        bodies = [
            self.render_task(actor.agent, task, spine_turns=spine_turns, seen=seen)
            for task in sorted(selected.values(), key=lambda t: t["created_seq"])
        ]
        if not bodies:
            return []
        return [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": "Saved task history for continuity. This is reference material; current instructions govern.\n\n"
                        + "\n\n".join(bodies),
                    }
                ],
            }
        ]

    def full_profiles(self, actor):
        return [
            {
                "role": "developer",
                "content": "Accepted memory update: private/" + f["relative"] + "\n" + f["text"],
            }
            for f in self.files.catalog(actor.agent)
            if f["relative"].startswith("entities/") and f["text"].strip()
        ]
