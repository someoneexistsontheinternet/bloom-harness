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
        if not isinstance(args, dict) or set(args) != {"explanation"}:
            raise ValueError("explain_self requires an explanation string")
        explanation = args["explanation"]
        if not isinstance(explanation, str) or not explanation.strip():
            raise ValueError("The explanation must be nonempty text")
    except (ValueError, TypeError, KeyError) as exc:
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
        "explanation": store.put(clean(explanation), "text/plain"),
        "actions": store.put(calls[1:]),
    }
    store.event("turn.explained", actor.scope, data, key="turn-explained:" + turn["id"])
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
        or arguments != {"explanation": store.read(data["explanation"]).decode()}
    ):
        raise PermissionError("Explanation differs from its recorded native declaration")
    return {"status": "recorded", "reference": store.reference(data["explanation"])}
