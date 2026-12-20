"""Stable task lineage and membership derived from recorded instructions."""

from .agents import Agents


class Tasks:
    def __init__(self, store):
        self.store = store
        self.agents = Agents(store)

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
        allowed = self.agents.instruction_senders(actor)
        for packet in packages:
            if (
                packet["kind"] != "message"
                or packet["recipient"] != actor.scope
                or packet["sender"] not in allowed
            ):
                continue
            source = self.original(packet["metadata"].get("origin") or packet["id"])
            if source and source["data"]["id"] == task["origin"]:
                self.store.event(
                    "task.assigned",
                    actor.scope,
                    {
                        "task": task["id"],
                        "origin": task["origin"],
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
