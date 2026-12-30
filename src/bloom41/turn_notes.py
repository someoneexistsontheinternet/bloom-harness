"""Persist declared action rationale before effects, without judging its conclusions."""

import json

from .store import atomic, digest, encoded


def configure(store, policy):
    if policy == "cli-default":
        if store.by_key("message-note-policy") or store.events("agent.created"):
            return
        policy = "astra"
    if policy is None:
        return
    if policy not in ("astra", "tools-only"):
        raise ValueError("Choose astra or tools-only message notes")
    old = store.by_key("message-note-policy")
    if old:
        if old["data"]["policy"] != policy:
            raise ValueError("This workspace retains its recorded message-note policy")
        return
    if store.events("agent.created"):
        raise ValueError("Select message-note policy when creating a fresh workspace")
    store.event("turn.note_policy", "workspace", {"policy": policy}, key="message-note-policy")


def message_notes_required(store, role):
    policy = store.by_key("message-note-policy")
    return role == "astra" and bool(policy and policy["data"]["policy"] == "astra")


def record(store, actor, turn, root, data):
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


def message_note(store, actor, turn, root, clean):
    from .messages import addressed

    text = store.read(turn["final"]).decode()
    if not text.strip():
        return None  # An empty response still parks without another paid turn.
    _, header = addressed(text)
    if not turn.get("requires_message_note") and "explain_self" not in header:
        return None
    try:
        note = header.get("explain_self")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("A substantive coordinator message needs a public explain_self note")
        lines = text.splitlines()
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
        body = "\n".join(lines[end + 1 :]).strip()
        if not body:
            raise ValueError("An explanation header alone is not an outgoing message")
        record(
            store,
            actor,
            turn,
            root,
            {
                "turn": turn["id"],
                "origin": turn.get("origin"),
                "call_id": None,
                "wait": False,
                "explanation": store.put(clean(note), "text/plain"),
                "actions": store.put([]),
                "format": "message-header",
            },
        )
        return None
    except (ValueError, TypeError) as exc:
        error = (
            str(exc)
            + ". Nothing was sent. Put explain_self: | with your observations and decision purpose in the YAML header, and the actual message after the closing --- in this same final response. No tool call is needed for a message-only turn. An empty response parks."
        )
        store.event(
            "turn.explanation_rejected",
            actor.scope,
            {"turn": turn["id"], "origin": turn.get("origin"), "error": error},
            key="explanation-rejected:" + turn["id"],
        )
        return error


def job_id(turn, call):
    return "job_" + digest(encoded([turn["id"], call["call_id"]]))[:24]


def batch_tool(definitions):
    """Use the frozen schema to distinguish executable and historical note tools."""
    return next(
        (
            d
            for d in definitions
            if d["name"] == "explain_self"
            and d["schema"]["parameters"]["properties"]
            .get("tools_calling", {})
            .get("items", {})
            .get("type")
            == "object"
        ),
        None,
    )


def action_calls(store, turn, native_calls):
    """Recorded actions may be explicit entries inside one native explanation call."""
    row = store.by_key("turn-explained:" + turn["id"])
    if row:
        if row["subject"] != turn["scope"]:
            raise PermissionError("Explanation belongs to another identity")
        return store.json(row["data"]["actions"])
    return [c for c in native_calls if c["name"] != "explain_self"]


def prepare(store, actor, turn, calls, root, clean):
    if not calls:
        return message_note(store, actor, turn, root, clean)
    notes = [c for c in calls if c["name"] == "explain_self"]
    required = turn.get("requires_explanation", False) and bool(calls)
    if not required and not notes:
        return None
    executable = batch_tool(turn["tools"]) is not None
    try:
        if len(notes) != 1 or calls[0] is not notes[0]:
            raise ValueError("The first native tool call must be exactly one explain_self")
        call = notes[0]
        if call.get("status", "completed") != "completed":
            raise ValueError("The explanation call is incomplete")
        args = json.loads(call["arguments"])
        specification = next(d for d in turn["tools"] if d["name"] == "explain_self")
        properties = specification["schema"]["parameters"]["properties"]
        explicit_wait = "wait" in properties
        declares_tools = "tools_calling" in properties
        executable = properties.get("tools_calling", {}).get("items", {}).get("type") == "object"
        allowed = {"explanation", "wait"} if explicit_wait else {"explanation"}
        if declares_tools:
            allowed.add("tools_calling")
        if not isinstance(args, dict) or set(args) - allowed or "explanation" not in args:
            raise ValueError("explain_self requires an explanation string")
        explanation = args["explanation"]
        if not isinstance(explanation, str) or not explanation.strip():
            raise ValueError("The explanation must be nonempty text")
        actions = calls[1:]
        if declares_tools:
            intended = args.get("tools_calling")
            if not isinstance(intended, list):
                raise ValueError("tools_calling must be a list of tool names")
            if executable:
                if intended and len(calls) != 1:
                    raise ValueError(
                        "tools_calling already executes its entries; do not also emit separate native calls in that response"
                    )
                planned = []
                for number, entry in enumerate(intended):
                    if (
                        not isinstance(entry, dict)
                        or set(entry) != {"name", "arguments"}
                        or not isinstance(entry["name"], str)
                        or not isinstance(entry["arguments"], dict)
                    ):
                        raise ValueError(
                            "Each tools_calling entry needs name and an arguments object"
                        )
                    name = entry["name"].removeprefix("functions.")
                    if name == "explain_self":
                        raise ValueError(
                            "An explanation batch cannot recursively call explain_self"
                        )
                    planned.append(
                        {
                            "call_id": call["call_id"] + ":" + str(number),
                            "name": name,
                            "arguments": encoded(entry["arguments"]).decode(),
                            "batch_call_id": call["call_id"],
                        }
                    )
                if planned:
                    actions = planned
            elif any(not isinstance(name, str) for name in intended):
                raise ValueError("tools_calling must be a list of tool names")
        waiting = args.get("wait", False)
        if type(waiting) is not bool:
            raise ValueError("wait must be a boolean")
        if (
            explicit_wait
            and len(calls) == 1
            and not actions
            and not waiting
            and not store.read(turn["final"]).decode().strip()
        ):
            raise ValueError(
                "An explanation alone does not execute its planned actions. Include the actual tool calls in the same response, or set wait=true when deliberately parking"
            )
    except (ValueError, TypeError, KeyError, StopIteration) as exc:
        error = str(exc) + (
            ". This tool batch was not executed. Supply the calls and their arguments inside explain_self.tools_calling."
            if executable
            else ". This tool batch was not executed. Resubmit it with explain_self first and the actual tool calls in the same response."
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
        "actions": store.put(actions),
        **({"tools_calling": intended} if declares_tools else {}),
        **({"executable": True} if executable else {}),
    }
    record(store, actor, turn, root, data)
    return None


def acknowledge(store, actor, job, arguments):
    row = store.by_key("turn-explained:" + str(job.get("turn")))
    if not row or row["subject"] != actor.scope or job.get("parent"):
        raise PermissionError("Only the declared native explanation can acknowledge this turn")
    data = row["data"]
    recorded = {
        "explanation": store.read(data["explanation"]).decode(),
        "wait": data.get("wait", False),
    }
    if "tools_calling" in data:
        recorded["tools_calling"] = data["tools_calling"]
    expected = "job_" + digest(encoded([data["turn"], data["call_id"]]))[:24]
    if (
        job["name"] != "explain_self"
        or job["id"] != expected
        or {"wait": False, **arguments} != recorded
        or type(arguments.get("wait", False)) is not bool
    ):
        raise PermissionError("Explanation differs from its recorded native declaration")
    result = {
        "status": "recorded",
        "turn": data["turn"],
        "reference": store.reference(data["explanation"]),
    }
    if data.get("executable"):
        result["tools_calling"] = []
        for call in store.json(data["actions"]):
            ident = job_id({"id": data["turn"]}, call)
            result["tools_calling"].append(
                {
                    "name": call["name"],
                    **(
                        {"status": "accepted", "job": ident}
                        if store.by_key("job:" + ident)
                        else {"status": "not_executed"}
                    ),
                }
            )
    return result
