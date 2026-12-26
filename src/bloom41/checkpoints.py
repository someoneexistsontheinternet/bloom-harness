"""Historical decision boundaries; recorded native items never execute a second time."""

from collections import Counter

from .agents import Agents


class Checkpoints:
    def __init__(self, store):
        self.store, self.agents = store, Agents(store)

    def scopes(self, actor):
        if not actor.branch:
            return {
                actor.agent,
                *[
                    r["subject"]
                    for r in self.store.events("branch.created")
                    if r["data"]["owner"] == actor.agent
                ],
            }
        scopes = {actor.scope}
        scope = actor.scope
        while scope != actor.agent:
            row = self.store.latest("branch.created", scope)
            if not row or row["data"]["owner"] != actor.agent:
                raise PermissionError("Invalid checkpoint ancestry")
            scope = row["data"]["parent_scope"]
            if scope in scopes:
                raise ValueError("Cyclic checkpoint ancestry")
            scopes.add(scope)
        return scopes

    def turn(self, actor, target, *, include_response=False):
        node = self.store.traces.resolve_turn(target)
        row = self.store.latest("turn.state", node["turn_id"] if node else target)
        if not row or row["data"]["scope"] not in self.scopes(actor):
            raise PermissionError("Checkpoint must belong to this owner or branch ancestry")
        turn = row["data"]
        if include_response and (
            turn["status"] != "completed" or not self.store.by_key("turn-history:" + turn["id"])
        ):
            raise ValueError("Response-inclusive checkpoints require a completed recorded turn")
        return turn

    def tail(self, seed):
        row = self.store.latest("turn.state", seed["turn"])
        if not row or row["data"]["status"] != "completed":
            raise ValueError("Checkpoint turn is not complete")
        turn = row["data"]
        if turn["request"] != seed["request"]:
            raise ValueError("Checkpoint request identity changed")
        request = self.store.json(seed["request"])
        history = self.store.by_key("turn-history:" + seed["turn"])
        if not history:
            raise ValueError("Checkpoint history is unavailable")
        items = self.store.json(history["data"]["items"])
        incoming = request["input"][
            turn.get("input_start", len(request["input"]) - len(turn.get("input_ids", []))) :
        ]
        if items[: len(incoming)] != incoming:
            raise ValueError("Recorded turn boundary does not match its native request")
        tail = items[len(incoming) :]
        calls = Counter(i["call_id"] for i in tail if i.get("type") == "function_call")
        results = Counter(i["call_id"] for i in tail if i.get("type") == "function_call_output")
        if calls != results:
            raise ValueError("Checkpoint has unmatched native tool calls/results")
        return tail

    def later_instructions(self, actor, checkpoint, current):
        history = self.store.by_key("turn-history:" + checkpoint["id"])
        after = (
            history["seq"] if history else self.store.traces.resolve_turn(checkpoint["id"])["seq"]
        )
        allowed = self.agents.instruction_senders(actor)
        current_ids = set(current.get("input_ids", []))
        blocks = []
        for row in self.store.events("message.prepared", after=after):
            p = row["data"]
            if (
                p["kind"] != "message"
                or p["recipient"] not in self.scopes(actor)
                or p["sender"] not in allowed
            ):
                continue
            if not self.store.by_key("message-delivered:" + p["id"]):
                continue
            if (
                p["metadata"].get("origin", p["id"]) != checkpoint.get("origin")
                and p["id"] not in current_ids
            ):
                continue
            blocks.append(
                f"Later instruction from {p['sender']} to {p['recipient']}:\n"
                + self.store.read(p["body"]).decode()
            )
        return "\n\n".join(blocks)
