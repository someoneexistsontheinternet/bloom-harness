"""Receipt-derived activity deltas for authored peer messages; no inference."""

from pathlib import Path
import json

from .evidence import SearchResult
from .references import FULL, MENTION, project
from .evidence_view import enabled
from .store import encoded


def arguments_view(name, args):
    if name == "memory_recall":
        return {"task": args.get("task"), "focused_query": bool(args.get("query"))}
    """Keep useful action arguments, not copies of code edits or private memory."""
    if name == "memory":
        return {
            **{
                key: args[key]
                for key in ("operation", "owner", "path", "revision", "task")
                if args.get(key) is not None
            },
            "changed_paths": [
                change.get("path", "new L1 record" if "record" in change else "semantic history")
                for change in args.get("changes") or []
                if isinstance(change, dict)
            ],
            "detail": "Memory content remains in its scoped version history",
        }
    if name == "edit_file":
        return {
            "path": args.get("path"),
            "text_characters": len(args.get("text") or ""),
            **({"replacements": len(args["replacements"])} if args.get("replacements") else {}),
            "detail": "Exact edit retained in sender history",
        }
    if name == "bash":
        command = args.get("command", "")
        return {
            **({"command": command} if len(command) <= 2000 else {}),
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


def entries(value):
    return [item for group in ("steps", "findings", "forks") for item in value.get(group, [])]


def remember(known, value):
    for item in entries(value):
        if "id" in item:
            known[item["id"]] = max(known.get(item["id"], -1), item["revision"])


def merge(known, versions):
    if known is not None:
        for ident, revision in versions.items():
            known[ident] = max(known.get(ident, -1), revision)


def unseen(value, known):
    return {
        **value,
        **{
            group: [i for i in value.get(group, []) if i["revision"] > known.get(i["id"], -1)]
            for group in ("steps", "findings", "forks")
        },
    }


def delivered(store, events, recipient, origin, sender):
    """Knowledge advances only when the exact frozen package was delivered."""
    known, traces, linked = {}, [], set()
    prepared = {e["subject"]: e["data"] for e in events if e["kind"] == "message.prepared"}
    for event in events:
        if event["kind"] != "message.delivered":
            continue
        p = prepared[event["subject"]]
        meta = p["metadata"]
        ref = meta.get("activity_trace")
        if p["recipient"] == recipient and meta.get("origin") == origin and ref:
            value = store.json({"sha256": ref.removeprefix("source:")})
            remember(known, value)
            if p["sender"] == sender:
                traces.append(ref)
                linked.update(value.get("previous") or [])
    return known, [ref for ref in traces if ref not in linked]


def private_sources(store):
    """Incremental classification for automatic research/evidence forwarding."""
    key = ("private-sources",)
    cursor, known = store.projections.get(key, (0, set()))
    for event in store.events(after=cursor):
        data, kind = event["data"], event["kind"]
        refs = []
        if kind.startswith("memory.") and not (
            kind == "memory.accepted" and event["subject"] == "shared"
        ):
            refs += [data.get(field) for field in ("source", "rendered", "result", "candidates")]
            if isinstance(data.get("files"), dict):
                refs += list(data["files"].values())
        if kind in ("model.started", "model.completed", "history.appended", "context.snapshot"):
            refs += [
                data.get(field) for field in ("request", "response", "items", "prefix", "original")
            ]
        if kind == "job.state" and data.get("name") in ("memory", "memory_recall"):
            refs.append(data.get("result"))
        if kind == "attachment.prepared" and data.get("provenance", {}).get("path"):
            path = Path(data["provenance"]["path"])
            for area in ("agents", "branches"):
                base = store.root / "workspace" / area
                if path.is_relative_to(base):
                    relative = path.relative_to(base).parts
                    if len(relative) > 1 and relative[1] in ("memory", "history"):
                        refs.append(data["source"])
        known.update(ref["sha256"] for ref in refs if isinstance(ref, dict) and "sha256" in ref)
        cursor = event["seq"]
    store.projections[key] = cursor, known
    return set(known)


def build(store, actor, turn, recipient, current_job):
    key = "activity-trace:" + turn["id"] + ":" + recipient
    previous = store.by_key(key)
    if previous:
        return store.json(previous["data"]["source"])
    events = store.events()
    through = events[-1]["seq"] if events else 0
    origin = turn.get("origin")
    known, previous_trace = delivered(store, events, recipient, origin, actor.scope)
    turns = {e["subject"]: e["data"] for e in events if e["kind"] == "turn.state"}
    selected = {
        ident: t
        for ident, t in turns.items()
        if t.get("scope") == actor.scope
        and (t.get("origin") == origin if origin else ident == turn["id"])
    }
    selected[turn["id"]] = turn
    first_turn = {}
    for event in events:
        if event["kind"] == "turn.state" and event["subject"] in selected:
            first_turn.setdefault(event["subject"], event)
    numbers = {ident: n + 1 for n, ident in enumerate(first_turn)}
    inputs = {ident for t in selected.values() for ident in t.get("input_ids", [])}
    jobs, first = {}, {}
    for e in events:
        if e["kind"] == "job.state" and e["data"].get("turn") in selected:
            old = jobs.get(e["subject"])
            # PID/lease bookkeeping is not a new tool outcome.
            if not old or any(
                old["data"].get(k) != e["data"].get(k) for k in ("status", "result", "error")
            ):
                jobs[e["subject"]] = e
            first.setdefault(e["subject"], e)
    steps, findings, children, references, job_readings = [], {}, {}, set(), {}
    private = private_sources(store)
    excluded = set()

    def reading(ref, *, seq, obtained, job=None):
        if ref.get("media") != "application/json":
            return
        value = SearchResult.maybe(store.read(ref))
        if not value:
            return
        record = value.record()
        if any(ref.removeprefix("source:") in private for ref in record["reference_files"]):
            excluded.add(value.result_id)
            return
        if job:
            job_readings.setdefault(job, set()).add(value.result_id)
        if value.result_id in findings:
            findings[value.result_id]["obtained"].add(obtained)
            findings[value.result_id]["last_seen_seq"] = max(
                seq, findings[value.result_id]["last_seen_seq"]
            )
            return
        references.add(value.result_id)
        findings[value.result_id] = {
            "id": "reading:" + value.result_id,
            "revision": 0,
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
                    "id": "turn:" + d["turn"],
                    "revision": e["seq"],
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
                    "id": "repair:" + str(e["seq"]),
                    "revision": e["seq"],
                    "seq": e["seq"],
                    "at": e["at"],
                    "kind": "protocol_repair",
                    "turn": d["turn"],
                    "error": d["error"],
                    "actions_executed": False,
                }
            )
        elif e["kind"] == "attachment.value" and d.get("job") in jobs:
            reading(d["source"], seq=e["seq"], obtained="reader/tool output", job=d["job"])
        elif e["kind"] == "message.prepared" and e["subject"] in inputs:
            for item in d["attachments"]:
                reading(item["source"], seq=e["seq"], obtained="received evidence")
        elif e["kind"] == "branch.created" and d["parent_scope"] == actor.scope:
            parent_turn = turns.get(d["seed"].get("turn"), {})
            if parent_turn.get("id") in selected:
                children[e["subject"]] = {
                    "id": "branch:" + e["subject"],
                    "revision": e["seq"],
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
            "id": "job:" + ident,
            "revision": row["seq"],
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
                        job=ident,
                    )
        if ident in job_readings:
            step["result_refs"] = sorted(job_readings[ident])
        steps.append(step)

    explained = {s["turn"] for s in steps if s["kind"] == "decision"}
    for ident, event in first_turn.items():
        if ident not in explained:
            steps.append(
                {
                    "id": "turn:" + ident,
                    "revision": event["seq"],
                    "seq": event["seq"],
                    "at": event["at"],
                    "kind": "turn",
                    "turn": ident,
                    "note": "No explanation recorded; authored messages remain separate.",
                }
            )
    for step in steps:
        step.update(actor=actor.scope, turn_number=numbers.get(step["turn"]))

    for e in events:
        d = e["data"]
        if (
            e["kind"] == "message.prepared"
            and (d["sender"] in children or e["subject"] in inputs)
            and d["recipient"] == actor.scope
            and d["metadata"].get("origin") == origin
            and store.by_key("message-delivered:" + e["subject"])
        ):
            trace = d["metadata"].get("activity_trace") or d["metadata"].get("investigation_trace")
            if d["sender"] in children:
                children[d["sender"]]["revision"] = e["seq"]
                children[d["sender"]]["reports"].append(
                    {"message": e["subject"], "seq": e["seq"], "at": e["at"], "trace": trace}
                )
            if trace:
                references.add(trace)
                shared = store.json({"sha256": trace.removeprefix("source:")})
                # Parent/peer reports already consumed by this sender carry the
                # same shared steps as owned-child reports. Preserve their original
                # IDs/revisions so relays and return paths deduplicate normally.
                if shared.get("type") == "activity_delta" and shared.get("origin") == origin:
                    # An actor already owns its original operations; a reply must
                    # not echo that actor's trail back through another sender.
                    steps.extend(s for s in shared["steps"] if s.get("actor") != recipient)
                    for finding in shared["findings"]:
                        findings.setdefault(
                            finding["result_id"], {**finding, "obtained": set(finding["obtained"])}
                        )
    used_readings, used_pages = [], set()
    if enabled(store):
        names = {
            e["data"]["prefix"] + str(e["seq"]): "source:" + e["subject"]
            for e in events
            if e["kind"] == "source.named"
        }
        used, prose = {}, []
        web_sources = {
            "source:" + e["data"]["source"]["sha256"]
            for e in events
            if e["kind"] == "web.file" and e["data"]["path"].endswith("page.txt")
        }
        page_results = {
            e["data"]["job"]: e["data"]["source"]
            for e in events
            if e["kind"] == "attachment.value" and e["data"].get("job") in jobs
        }

        def mark(ref, seq):
            if not isinstance(ref, str):
                return
            tail = ref.removeprefix("source:").rsplit("/", 1)[-1]
            canonical = names.get(tail, ref if FULL.fullmatch(ref) else "source:" + tail)
            used[canonical] = max(seq, used.get(canonical, 0))

        def mentioned(text, seq):
            prose.append((text, seq))
            for ref in MENTION.findall(text):
                mark(ref, seq)

        for e in events:
            d = e["data"]
            if e["kind"] == "turn.explained" and d["turn"] in selected:
                mentioned(store.read(d["explanation"]).decode(), e["seq"])
                for action in d.get("tools_calling", []):
                    if not isinstance(action, dict):
                        continue
                    args = action.get("arguments", {})
                    if (
                        action["name"] == "edit_file"
                        and "memory" not in Path(args.get("path", "")).parts
                    ):
                        mentioned(args.get("text") or "", e["seq"])
                        for change in args.get("replacements", []):
                            mentioned(change.get("new", ""), e["seq"])
            elif e["kind"] == "message.prepared" and e["subject"] in inputs:
                for ref in d["metadata"].get("used_readings", []):
                    mark(ref, e["seq"])
                granted_pages = {
                    "source:" + a["source"]["sha256"]
                    for a in d["attachments"]
                    if a.get("source_view")
                }
                used_pages.update(
                    ref
                    for ref in d["metadata"].get("used_source_pages", [])
                    if ref in granted_pages
                )
        for ident, t in selected.items():
            if t.get("final"):
                mentioned(
                    store.read(t["final"]).decode(), first_turn.get(ident, {"seq": through})["seq"]
                )
        for e in jobs.values():
            j = e["data"]
            if j.get("parent") or j["status"] != "completed":
                continue
            args = j["arguments"]
            if j["name"] in ("read_file", "read_result", "extract"):
                for field in ("path", "result_id"):
                    mark(args.get(field), e["seq"])
                if j.get("result"):
                    result = store.json(j["result"])
                    if isinstance(result, dict):
                        mark(result.get("source_id"), e["seq"])
                        mark(result.get("result_id"), e["seq"])
                        if (
                            j["name"] == "read_file"
                            and result.get("source_id") in web_sources
                            and j["id"] in page_results
                        ):
                            used_pages.add("source:" + page_results[j["id"]]["sha256"])
            elif j["name"] == "search" and args.get("urls"):
                mentioned("\n".join(args["urls"]), e["seq"])
        for finding in findings.values():
            seq = max(
                finding.get("used_seq", 0),
                used.get(finding["result_id"], 0),
                used.get(finding["source_id"], 0),
                max(
                    (seq for text, seq in prose if finding.get("url") and finding["url"] in text),
                    default=0,
                ),
            )
            if seq:
                finding.update(used=True, used_seq=seq, revision=max(seq, finding["revision"]))
                used_readings.append(finding["result_id"])
        curated_sources = {f["source_id"] for f in findings.values() if f.get("used")}
        valid_pages = set()
        for ref in used_pages:
            try:
                page = store.json({"sha256": ref.removeprefix("source:")})
                if (
                    isinstance(page, dict)
                    and page.get("source_id") in web_sources
                    and page["source_id"] not in curated_sources
                ):
                    valid_pages.add(ref)
            except (ValueError, OSError, UnicodeError):
                continue
        used_pages = valid_pages
    for finding in findings.values():
        finding["obtained"] = sorted(finding["obtained"])
    latest = {}
    for step in steps:
        if step["revision"] > latest.get(step["id"], {}).get("revision", -1):
            latest[step["id"]] = step
    steps = sorted(latest.values(), key=lambda s: s["seq"])
    delta = unseen(
        {"steps": steps, "findings": list(findings.values()), "forks": list(children.values())},
        known,
    )
    steps, findings, children = delta["steps"], delta["findings"], delta["forks"]
    references = {f["result_id"] for f in findings}
    references.update(used_readings)
    references.update(used_pages)
    for child in children:
        # Forward only new child packages; previous-delta pointers are retrieval
        # links, deliberately absent from reference_files to avoid recursive growth.
        child["reports"] = [p for p in child["reports"] if p["seq"] > known.get(child["id"], -1)]
        references.update(p["trace"] for p in child["reports"] if p["trace"])
    value = {
        "type": "activity_delta",
        "version": 1,
        "sender": actor.scope,
        "origin": origin,
        "report_turn": turn["id"],
        "through_receipt": through,
        **(
            {"used_readings": sorted(used_readings), "used_source_pages": sorted(used_pages)}
            if enabled(store)
            else {}
        ),
        "previous": previous_trace,
        "scope": "Current recorded assignment"
        if origin
        else "Current turn only; no recorded assignment origin",
        "steps": steps,
        "findings": findings,
        "forks": children,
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
        "activity.trace",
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


def action_details(name, args):
    """Research purpose first; capture/transport internals stay in the exact trace."""
    if name == "extract":
        context = args.get("context") or {}
        return {
            "question": args.get("question"),
            "source": context.get("url") or args.get("path"),
            **({"images": len(args["images"])} if args.get("images") else {}),
        }
    fields = {
        "search": ("question", "query", "urls"),
        "read_result": ("result_id", "section", "start", "limit"),
        "read_file": ("path", "start", "end", "start_char", "end_char"),
        "fork_self": ("question", "questions"),
        "create_agent": ("name", "responsibility"),
        "edit_file": ("path", "replacements", "text_characters"),
        "memory": ("operation", "owner", "path", "revision", "task", "changed_paths"),
        "send_message": ("recipient",),
        "bash": ("command", "command_characters", "command_complete"),
    }.get(name)
    if fields:
        return {k: args[k] for k in fields if k in args}
    if len(encoded(args)) <= 1600:
        return args
    return {
        **{k: args[k] for k in ("question", "query", "path", "result_id") if k in args},
        "detail": "Full arguments retained in the activity record",
    }


def preview(store, value, *, known=None):
    """Incremental investigation notes, not a second execution log or a model summary."""
    known = known or {}
    delta = unseen(value, known)
    render = lambda v: project(v, store.present_reference)
    groups = {}
    for step in delta["steps"]:
        lines = groups.setdefault((step.get("actor", value["sender"]), step.get("turn_number")), [])
        if step["kind"] == "decision":
            if step.get("explanation"):
                lines.append(step["explanation"])  # Keep the authored note and conditions intact.
            continue
        if step["kind"] == "turn":
            continue  # An empty/native-text turn is already represented by its message.
        name = step.get("tool", step["kind"])
        failed = bool(step.get("error") or step.get("exit_code")) or step.get("status") in (
            "failed",
            "uncertain",
            "cancelled",
        )
        args = step.get("arguments", {})
        if not failed and (
            step.get("parent")
            or name == "send_message"
            or name == "edit_file"
            and Path(args.get("path", "")).name == "plan.md"
        ):
            continue
        line = name + ": " + step.get("status", "recorded")
        if step.get("id") not in known and args:
            details = render(action_details(name, args))
            line += "; " + "; ".join(
                key + "=" + (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
                for key, v in details.items()
                if v is not None
            )
        if step.get("result_refs"):
            line += " → " + ", ".join(store.present_reference(ref) for ref in step["result_refs"])
        if step.get("error"):
            line += "; " + step["error"]
        if step.get("exit_code"):
            line += "; exit " + str(step["exit_code"])
        lines.append("- " + line)
    parts = [
        f"{actor}, turn {number}:\n" + "\n".join(lines)
        for (actor, number), lines in groups.items()
        if lines
    ]
    for child in delta["forks"]:
        parts.append("Investigation " + child["scope"] + ": " + child["question"])
    if delta["findings"]:
        parts.append(
            "Saved readings available: "
            + ", ".join(store.present_reference(f["result_id"]) for f in delta["findings"])
        )
    return "Investigation update:\n" + "\n\n".join(parts) if parts else ""
