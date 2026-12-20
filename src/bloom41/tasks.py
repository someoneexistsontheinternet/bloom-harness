"""Stable task lineage and membership derived from recorded instructions."""

from .agents import Agents


class Tasks:
    def __init__(self, store):
        self.store = store
        self.agents = Agents(store)

    def anchor(self, packet):
        if packet["sender"] == "user":
            return packet["id"]
        turn = self.store.latest("turn.state", packet["metadata"].get("turn"))
        if turn and turn["data"].get("scope") == packet["sender"]:
            if turn["data"].get("focus_anchor"):
                return turn["data"]["focus_anchor"]
            direct = [
                self.store.by_key("message-prepare:" + ident)
                for ident in turn["data"].get("input_ids", [])
            ]
            users = [row for row in direct if row and row["data"]["sender"] == "user"]
            if users:
                return users[-1]["data"]["id"]
        original = self.original(packet["metadata"].get("origin") or packet["id"])
        return original["data"]["id"] if original else packet["id"]

    def order(self, anchor):
        row = self.store.by_key("message-prepare:" + str(anchor))
        return row["seq"] if row else 0

    def focus(self, actor):
        row = self.store.latest("task.focus", actor.scope)
        if row:
            return row["data"]
        candidates = []
        for assignment in self.store.events("task.assigned", actor.scope):
            packet = self.store.by_key("message-prepare:" + assignment["data"]["instruction"])
            if packet:
                candidates.append(
                    {"origin": assignment["data"]["origin"], "anchor": self.anchor(packet["data"])}
                )
        if actor.branch:
            branch = self.store.latest("branch.created", actor.branch)
            turn = self.store.latest("turn.state", branch["data"]["seed"].get("turn"))
            if turn and turn["data"].get("origin"):
                candidates.append(
                    {
                        "origin": turn["data"]["origin"],
                        "anchor": turn["data"].get("focus_anchor") or turn["data"]["origin"],
                    }
                )
        return (
            max(candidates, key=lambda value: self.order(value["anchor"])) if candidates else None
        )

    def selection(self, actor, packages):
        """An instruction changes focus; later background provenance does not."""
        allowed = self.agents.instruction_senders(actor)
        users = [p for p in packages if p["kind"] == "message" and p["sender"] == "user"]
        if users:
            packet = users[-1]
            return {
                "origin": packet["metadata"].get("origin") or packet["id"],
                "anchor": packet["id"],
            }
        role = self.agents.get(actor)["role"]
        current = self.focus(actor) if role in ("astra", "sol") else None
        assignments = [
            p
            for p in packages
            if p["kind"] == "message" and p["sender"] in allowed and p["metadata"].get("origin")
        ]
        for packet in assignments:
            proposed = {"origin": packet["metadata"]["origin"], "anchor": self.anchor(packet)}
            if current is None or (
                self.order(proposed["anchor"]),
                self.order(proposed["origin"]),
            ) > (self.order(current["anchor"]), self.order(current["origin"])):
                current = proposed
        if current:
            return current
        origin = next(
            (p["metadata"]["origin"] for p in packages if p["metadata"].get("origin")),
            packages[0]["id"],
        )
        return {"origin": origin, "anchor": origin}

    def original(self, origin):
        seen = set()
        while origin:
            if origin in seen:
                raise ValueError("Task origin contains a cycle")
            seen.add(origin)
            row = self.store.by_key("message-prepare:" + origin)
            if not row:
                return None
            parent = row["data"]["metadata"].get("origin")
            if not parent or parent == origin:
                return row
            origin = parent
        return None

    def ensure(self, origin):
        original = self.original(origin)
        if not original:
            return None
        data = original["data"]
        task = {
            "id": "t" + str(original["seq"]),
            "origin": data["id"],
            "instruction": data["body"],
            "sender": data["sender"],
            "recipient": data["recipient"],
        }
        return self.store.event(
            "task.created", task["id"], task, key="task-origin:" + task["origin"]
        )["data"]

    def get(self, value):
        row = self.store.latest("task.created", value) or self.store.by_key("task-origin:" + value)
        if not row:
            raise ValueError("Unknown task; inspect tasks or use its recorded origin")
        return row["data"]

    def register(self, actor, packages, origin):
        task = self.ensure(origin)
        if not task:
            return None  # Legacy records can lack a recoverable origin.
        if self.agents.get(actor)["role"] not in ("astra", "sol"):
            return task["id"]
        focus = self.selection(actor, packages)
        if focus["origin"] == origin:
            self.store.event(
                "task.focus",
                actor.scope,
                {**focus, "task": task["id"]},
                key="task-focus:" + actor.scope + ":" + focus["anchor"] + ":" + origin,
            )
        allowed = self.agents.instruction_senders(actor)
        for packet in packages:
            if (
                packet["kind"] != "message"
                or packet["recipient"] != actor.scope
                or packet["sender"] not in allowed
            ):
                continue
            source = self.original(packet["metadata"].get("origin") or packet["id"])
            assigned = self.ensure(source["data"]["id"]) if source else None
            if assigned:
                self.store.event(
                    "task.assigned",
                    actor.scope,
                    {
                        "task": assigned["id"],
                        "origin": assigned["origin"],
                        "instruction": packet["id"],
                        "sender": packet["sender"],
                    },
                    key="task-assignment:" + actor.scope + ":" + packet["id"],
                )
        return task["id"]

    def member(self, actor, task):
        self.agents.get(actor)
        task = self.get(task)
        if any(
            row["data"]["task"] == task["id"]
            for row in self.store.events("task.assigned", actor.scope)
        ):
            return True
        if actor.branch:
            seed = self.store.latest("branch.created", actor.branch)["data"]["seed"]
            turn = self.store.latest("turn.state", seed.get("turn", ""))
            origin = self.original(turn["data"].get("origin")) if turn else None
            return bool(origin and origin["data"]["id"] == task["origin"])
        return False

    def listing(self):
        return [
            {
                "task": row["subject"],
                "origin": row["data"]["origin"],
                "members": sorted(
                    {
                        assignment["subject"]
                        for assignment in self.store.events("task.assigned")
                        if assignment["data"]["task"] == row["subject"]
                    }
                ),
            }
            for row in self.store.events("task.created")
        ]
