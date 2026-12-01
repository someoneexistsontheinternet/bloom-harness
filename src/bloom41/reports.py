"""Deterministic, task-scoped investigation trails attached to ordinary reports."""

from pathlib import Path

from .evidence import SearchResult
from .references import FULL, project
from .store import encoded


def arguments_view(name, args):
    """Keep useful action arguments, not copies of code edits or private memory."""
    if name == "edit_file":
        return {
            "path": args.get("path"),
            "text_characters": len(args.get("text", "")),
            "detail": "Exact edit retained in sender history",
        }
    if name == "bash":
        command = args.get("command", "")
        return {
            "command": command[:2000],
            "command_characters": len(command),
            "command_complete": len(command) <= 2000,
            "timeout": args.get("timeout"),
        }
    if name == "send_message":
        return {
            "recipient": args.get("recipient"),
            "content_kinds": sorted(args.get("attachments", args.get("additional_content")) or {}),
        }
    return args


def build(store, actor, turn, recipient, current_job):
    key = "report-trace:" + turn["id"] + ":" + recipient
    previous = store.by_key(key)
    if previous:
        return store.json(previous["data"]["source"])
    events = store.events()
    through = events[-1]["seq"] if events else 0
    origin = turn.get("origin")
    turns = {e["subject"]: e["data"] for e in events if e["kind"] == "turn.state"}
    selected = {
        ident: t
        for ident, t in turns.items()
        if t.get("scope") == actor.scope
        and (t.get("origin") == origin if origin else ident == turn["id"])
    }
    selected[turn["id"]] = turn
    inputs = {ident for t in selected.values() for ident in t.get("input_ids", [])}
    jobs, first = {}, {}
    for e in events:
        if e["kind"] == "job.state" and e["data"].get("turn") in selected:
            jobs[e["subject"]] = e
            first.setdefault(e["subject"], e)
    steps, findings, children, references = [], {}, {}, set()
    private_sources = set()
    for e in events:
        data = e["data"]
        if e["kind"] == "memory.accepted" and e["subject"] != "shared":
            private_sources.add(data["source"]["sha256"])
        if e["kind"] in (
            "model.started",
            "model.completed",
            "history.appended",
            "context.snapshot",
        ):
            for field in ("request", "response", "items", "prefix"):
                if isinstance(data.get(field), dict) and "sha256" in data[field]:
                    private_sources.add(data[field]["sha256"])
        if e["kind"] == "attachment.prepared" and data.get("provenance", {}).get("path"):
            path = Path(data["provenance"]["path"])
            for area in ("agents", "branches"):
                base = store.root / "workspace" / area
                if path.is_relative_to(base):
                    relative = path.relative_to(base).parts
                    if len(relative) > 1 and relative[1] in ("memory", "history"):
                        private_sources.add(data["source"]["sha256"])
    excluded = set()

    def reading(ref, *, seq, obtained):
        if ref.get("media") != "application/json":
            return
        value = SearchResult.maybe(store.read(ref))
        if not value:
            return
        record = value.record()
        if any(ref.removeprefix("source:") in private_sources for ref in record["reference_files"]):
            excluded.add(value.result_id)
            return
        if value.result_id in findings:
            findings[value.result_id]["obtained"].add(obtained)
            findings[value.result_id]["last_seen_seq"] = max(
                seq, findings[value.result_id]["last_seen_seq"]
            )
            return
        references.add(value.result_id)
        findings[value.result_id] = {
            "seq": seq,
            "last_seen_seq": seq,
            "result_id": value.result_id,
            "source_id": record["source_id"],
            "question": record["question"],
            "finding": record["summary"],
            "limitations": record["limitations"],
            "obtained": {obtained},
            "url": record["context"].get("url"),
        }

    for e in events:
        d = e["data"]
        if e["kind"] == "turn.explained" and d["turn"] in selected:
            steps.append(
                {
                    "seq": e["seq"],
                    "at": e["at"],
                    "kind": "decision",
                    "turn": d["turn"],
                    "explanation": store.read(d["explanation"]).decode(),
                    "waiting": d.get("wait", False),
                    **(
                        {
                            "tools_calling": [
                                {
                                    "name": c["name"],
                                    "arguments": arguments_view(
                                        c["name"].removeprefix("functions."), c["arguments"]
                                    ),
                                }
                                for c in d["tools_calling"]
                            ]
                            if d.get("executable")
                            else d["tools_calling"]
                        }
                        if "tools_calling" in d
                        else {}
                    ),
                }
            )
        elif e["kind"] == "turn.explanation_rejected" and d["turn"] in selected:
            steps.append(
                {
                    "seq": e["seq"],
                    "at": e["at"],
                    "kind": "protocol_repair",
                    "turn": d["turn"],
                    "error": d["error"],
                    "actions_executed": False,
                }
            )
        elif e["kind"] == "attachment.value" and d.get("job") in jobs:
            reading(d["source"], seq=e["seq"], obtained="reader/tool output")
        elif e["kind"] == "message.prepared" and e["subject"] in inputs:
            for item in d["attachments"]:
                reading(item["source"], seq=e["seq"], obtained="received evidence")
        elif e["kind"] == "branch.created" and d["parent_scope"] == actor.scope:
            parent_turn = turns.get(d["seed"].get("turn"), {})
            if parent_turn.get("id") in selected:
                children[e["subject"]] = {
                    "scope": e["subject"],
                    "question": d["question"],
                    "created_at": e["at"],
                    "reports": [],
                }

    for ident, row in jobs.items():
        job = row["data"]
        if job["name"] == "explain_self" or ident == current_job:
            continue
        step = {
            "seq": first[ident]["seq"],
            "at": first[ident]["at"],
            "kind": "tool",
            "turn": job.get("turn"),
            "job": ident,
            "parent": job.get("parent"),
            **({"batch": job["batch"]} if job.get("batch") else {}),
            "tool": job["name"],
            "arguments": arguments_view(job["name"], job["arguments"]),
            "status": job["status"],
            "last_receipt_at": row["at"],
        }
        if job.get("error"):
            step["error"] = job["error"]
        if job.get("result"):
            result = store.json(job["result"])
            if isinstance(result, dict):
                if result.get("exit_code"):
                    step["exit_code"] = result["exit_code"]
                    step["error"] = (
                        "Command returned nonzero; exact output retained in sender history"
                    )
                if job["name"] == "read_result" and FULL.fullmatch(result.get("result_id", "")):
                    reading(
                        {"sha256": result["result_id"][7:], "media": "application/json"},
                        seq=row["seq"],
                        obtained="retrieved existing reading",
                    )
        steps.append(step)

    for e in events:
        d = e["data"]
        if (
            e["kind"] == "message.prepared"
            and d["sender"] in children
            and d["recipient"] == actor.scope
            and d["metadata"].get("origin") == origin
        ):
            trace = d["metadata"].get("investigation_trace")
            children[d["sender"]]["reports"].append(
                {"message": e["subject"], "at": e["at"], "trace": trace}
            )
            if trace:
                references.add(trace)
    for finding in findings.values():
        finding["obtained"] = sorted(finding["obtained"])
    steps.sort(key=lambda s: s["seq"])
    value = {
        "type": "investigation_trace",
        "version": 1,
        "sender": actor.scope,
        "origin": origin,
        "report_turn": turn["id"],
        "through_receipt": through,
        "scope": "Current recorded assignment"
        if origin
        else "Current turn only; no recorded assignment origin",
        "steps": steps,
        "findings": list(findings.values()),
        "forks": list(children.values()),
        "counts": {
            "decisions": sum(s["kind"] == "decision" for s in steps),
            "tools": sum(s["kind"] == "tool" for s in steps),
            "readings": len(findings),
            "forks": len(children),
            "private_readings_excluded": len(excluded),
            "protocol_repairs": sum(s["kind"] == "protocol_repair" for s in steps),
            "failures": sum(s.get("status") == "failed" or bool(s.get("exit_code")) for s in steps),
            "cancelled": sum(s.get("status") == "cancelled" for s in steps),
            "uncertain": sum(s.get("status") == "uncertain" for s in steps),
            "pending": sum(
                s.get("status") in ("prepared", "launching", "running", "cancelling") for s in steps
            ),
        },
        "limitations": [
            "Explanations are the author's declared rationale, not verification that it is correct.",
            "Captured/read/received evidence is not proof that every material finding was incorporated.",
            "Only recorded actions and declared gaps are visible; uninvestigated hypotheses cannot be inferred from absence.",
            "Exact large commands, edits, private memory and native model inputs remain in sender history, not copied into this report.",
        ],
        "reference_files": sorted(references),
    }
    value["summary"] = preview(store, value)
    ref = store.put(value)
    store.event(
        "report.trace",
        actor.scope,
        {
            "turn": turn["id"],
            "recipient": recipient,
            "origin": origin,
            "source": ref,
            "through": through,
        },
        key=key,
    )
    return value


def preview(store, value, maximum=16_000):
    """Bound only the initial view. Full explanations and chronology remain attached."""
    view = {
        "sender": value["sender"],
        "scope": value["scope"],
        "counts": value["counts"],
        "findings": [],
        "recent_decisions": [],
        "failures": [],
        "forks": [],
        "omitted": {},
        "read_more": "The complete investigation timeline is attached; read_file retrieves it without inference.",
    }
    render = lambda v: project(v, store.present_reference)
    groups = {
        "failures": [s for s in value["steps"] if s.get("error")],
        "forks": value["forks"],
        "findings": sorted(value["findings"], key=lambda f: f["last_seen_seq"], reverse=True),
        "recent_decisions": [s for s in reversed(value["steps"]) if s["kind"] == "decision"],
    }
    # Reserve space for rationale as well as evidence. Keep whole entries, never
    # clip a qualification or invent a summary of a model's explanation.
    for key, items in groups.items():
        used = 0
        for item in items:
            view[key].append(item)
            limit = (
                maximum
                if key == "recent_decisions"
                else maximum // 4
                if key in ("failures", "forks")
                else maximum * 3 // 4
            )
            if len(encoded(render(view))) > limit:
                view[key].pop()
                continue
            used += 1
        view["omitted"][key] = len(items) - used
    return (
        "Investigation trail (recorded operations; full detail attached):\n"
        + encoded(render(view)).decode()
    )
