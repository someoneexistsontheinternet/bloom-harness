"""Persist declared action rationale before effects, without judging its conclusions."""

import json

from .store import atomic, digest, encoded


def prepare(store, actor, turn, calls, root, clean):
    notes = [c for c in calls if c["name"] == "explain_self"]
    required = turn.get("requires_explanation", False) and bool(calls)
    if not required and not notes:
        return None
    try:
        if len(notes) != 1 or calls[0] is not notes[0]:
            raise ValueError("The first native tool call must be exactly one explain_self")
        call = notes[0]
        if call.get("status", "completed") != "completed":
            raise ValueError("The explanation call is incomplete")
        args = json.loads(call["arguments"])
        specification = next(d for d in turn["tools"] if d["name"] == "explain_self")
        explicit_wait = "wait" in specification["schema"]["parameters"]["properties"]
        allowed = {"explanation", "wait"} if explicit_wait else {"explanation"}
        if not isinstance(args, dict) or set(args) - allowed or "explanation" not in args:
            raise ValueError("explain_self requires an explanation string")
        explanation = args["explanation"]
        if not isinstance(explanation, str) or not explanation.strip():
            raise ValueError("The explanation must be nonempty text")
        waiting = args.get("wait", False)
        if type(waiting) is not bool:
            raise ValueError("wait must be a boolean")
        if (
            explicit_wait
            and len(calls) == 1
            and not waiting
            and not store.read(turn["final"]).decode().strip()
        ):
            raise ValueError(
                "An explanation alone does not execute its planned actions. Include the actual tool calls in the same response, or set wait=true when deliberately parking"
            )
    except (ValueError, TypeError, KeyError, StopIteration) as exc:
        error = (
            str(exc)
            + ". This entire tool batch was not executed. Resubmit it with explain_self first, explaining the tool choices and their specific arguments."
        )
        store.event(
            "turn.explanation_rejected",
            actor.scope,
            {"turn": turn["id"], "origin": turn.get("origin"), "error": error},
            key="explanation-rejected:" + turn["id"],
        )
        return error
    data = {
        "turn": turn["id"],
        "origin": turn.get("origin"),
        "call_id": call["call_id"],
        "wait": waiting,
        "explanation": store.put(clean(explanation), "text/plain"),
        "actions": store.put(calls[1:]),
    }
    key = "turn-explained:" + turn["id"]
    previous = store.by_key(key)
    if previous:
        old = previous["data"]
        if previous["subject"] != actor.scope or {**old, "wait": old.get("wait", False)} != data:
            raise ValueError("Explanation differs from the recorded declaration")
        data = old
    else:
        store.event("turn.explained", actor.scope, data, key=key)
    atomic(root / "outbound" / turn["id"] / "explanation.txt", store.read(data["explanation"]))
    store.expose(data["explanation"], root)
    return None


def acknowledge(store, actor, job, arguments):
    row = store.by_key("turn-explained:" + str(job.get("turn")))
    if not row or row["subject"] != actor.scope or job.get("parent"):
        raise PermissionError("Only the declared native explanation can acknowledge this turn")
    data = row["data"]
    expected = "job_" + digest(encoded([data["turn"], data["call_id"]]))[:24]
    if (
        job["name"] != "explain_self"
        or job["id"] != expected
        or set(arguments) - {"explanation", "wait"}
        or arguments.get("explanation") != store.read(data["explanation"]).decode()
        or type(arguments.get("wait", False)) is not bool
        or arguments.get("wait", False) != data.get("wait", False)
    ):
        raise PermissionError("Explanation differs from its recorded native declaration")
    return {"status": "recorded", "reference": store.reference(data["explanation"])}
