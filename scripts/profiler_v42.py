"""Receipt-derived memory/review/recall views for the v4.2 profiler."""

from collections import Counter
import difflib
import hashlib
import json

from profile_run import micros, public, union


def augment(trace, data, write_detail, metadata=None):
    metadata = metadata or {}
    rows, keys = trace.events, trace.keys
    events = {e["n"]: e for e in data["events"]}
    roots = (trace.root, trace.run_directory.parents[2])
    edges = {tuple(edge) for edge in data["edges"]}
    models = {r["data"]["id"]: r for r in trace.kinds["model.started"]}
    completed = {r["data"]["id"]: r for r in trace.kinds["model.completed"]}
    failed = {r["data"]["id"]: r for r in trace.kinds["model.failed"]}
    branches = {r["subject"]: r for r in trace.kinds["branch.created"]}

    def edge(a, b, reason):
        if a and b and a != b and a in events and b in events:
            edges.add((a, b, reason))

    def number(key):
        return keys[key]["seq"] if key in keys else None

    def detail(row, title, value):
        path = (
            "v41-details/"
            + hashlib.sha256((row["key"] + title).encode()).hexdigest()[:24]
            + ".json"
        )
        write_detail(path, public(value, roots))
        events[row["seq"]].setdefault("details", []).append([title, path])
        return path

    def annotate(row, lane, label, facts=()):
        events[row["seq"]].update(l=lane, label=label, facts=list(facts))

    def text(ref):
        if not ref:
            return ""
        value = trace.object(ref)
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)

    def span(start, end, lane, label, category, kind="task"):
        if not end:
            return
        data["spans"].append(
            {
                "id": "v42:" + start["key"],
                "a": start["seq"],
                "b": end["seq"],
                "u": start["us"] - trace.first,
                "v": end["us"] - trace.first,
                "l": lane,
                "label": label,
                "category": category,
                "k": kind,
                "measurement": "Receipt-to-receipt wall interval, including asynchronous waiting. Model calls are shown separately.",
            }
        )
        edge(start["seq"], end["seq"], label)

    for lane, label, role in (
        ("reviews", "Historical reviews", "Fork"),
        ("answers", "Answer review", "Runtime"),
        ("board", "Investigation board", "Runtime"),
        ("revisions", "Memory revisions", "Runtime"),
        ("recall", "Memory recall", "Luna"),
        ("handover", "Context handover", "Runtime"),
    ):
        data["lanes"].append({"id": lane, "label": label, "role": role})
    for row in rows:
        if row["kind"].startswith("memory.recall_"):
            events[row["seq"]]["l"] = "recall"
        elif row["kind"].startswith("context.shadow_") or (
            row["kind"] == "context.snapshot" and row["data"].get("shadow")
        ):
            events[row["seq"]]["l"] = "handover"

    calls, input_tokens, cached_tokens, output_tokens, reported = [], 0, 0, 0, 0
    for ident, row in models.items():
        end = completed.get(ident) or failed.get(ident)
        usage = (end or {}).get("data", {}).get("usage") or {}
        cache = usage.get("input_tokens_details", {}).get("cached_tokens")
        history_cache = sum(
            i.get("cached_tokens", 0)
            for i in usage.get("attribution", {}).get("items", {}).values()
        )
        entry = {
            "event": row["seq"],
            "scope": row["subject"],
            "profile": row["data"].get("profile"),
            "persona": trace.role_name(row["data"].get("profile", ""), row["seq"]),
            "purpose": row["data"].get("purpose"),
            "input": usage.get("input_tokens"),
            "cached": cache,
            "history_cached": history_cache if "attribution" in usage else None,
            "output": usage.get("output_tokens"),
            "status": "completed"
            if ident in completed
            else "failed"
            if ident in failed
            else "unsettled",
        }
        calls.append(entry)
        if usage:
            reported += 1
            input_tokens += usage.get("input_tokens", 0)
            cached_tokens += cache or 0
            output_tokens += usage.get("output_tokens", 0)
        facts = [
            ["Purpose", entry["purpose"]],
            ["Input tokens", entry["input"]],
            ["Cached input", cache],
            ["Cached history", entry["history_cached"]],
            ["Output tokens", entry["output"]],
        ]
        for event in (row, end):
            if event:
                events[event["seq"]]["facts"] = facts
        lane = (
            "recall"
            if entry["purpose"] == "memory_recall"
            else "handover"
            if entry["purpose"] in ("shadow_probe", "shadow_alignment")
            else None
        )
        if lane:
            for event in (row, end):
                if event:
                    events[event["seq"]]["l"] = lane
            for operation in data["spans"]:
                if operation["id"] == "model:" + ident:
                    operation["l"] = lane

    revisions, by_source = [], {}
    for row in trace.kinds["memory.accepted"]:
        d, task = row["data"], row["data"].get("task") or {}
        previous = d.get("previous")
        previous_ref = by_source.get(previous) if isinstance(previous, str) else previous
        before, after = text(previous_ref), text(d["source"])
        entry = {
            "event": row["seq"],
            "revision": "v" + str(row["seq"]),
            "owner": row["subject"],
            "editor": d.get("editor", row["subject"]),
            "path": d["path"],
            "status": task.get("status"),
            "checkpoint": number("model-started:" + str(d.get("approval_turn"))),
            "review": task.get("review_id"),
            "previous_available": not previous or bool(previous_ref),
        }
        entry["detail"] = detail(
            row,
            "Memory revision and exact diff",
            {
                **entry,
                "before": before
                if not previous or previous_ref
                else "Previous original unavailable in this recording",
                "after": after,
                "diff": "".join(
                    difflib.unified_diff(
                        before.splitlines(True),
                        after.splitlines(True),
                        fromfile="previous",
                        tofile=entry["revision"],
                    )
                ),
            },
        )
        annotate(
            row,
            "revisions",
            entry["revision"] + " · " + d["path"],
            [
                ["Editor", entry["editor"]],
                ["Task status", entry["status"]],
                [
                    "Definition checkpoint",
                    "#" + str(entry["checkpoint"]) if entry["checkpoint"] else "Not recorded",
                ],
            ],
        )
        edge(entry["checkpoint"], row["seq"], "authorizes memory revision")
        revisions.append(entry)
        by_source[d["source"]["sha256"]] = d["source"]

    reviews = []
    for ordinal, row in enumerate(trace.kinds["task.review_requested"], 1):
        d = row["data"]
        reports = []
        for message in trace.kinds["message.prepared"]:
            p = message["data"]
            if (
                p["sender"] == d["branch"]
                and p["recipient"] == d["owner"]
                and p["kind"] == "message"
            ):
                delivered = keys.get("message-delivered:" + p["id"])
                consumed = keys.get("message-consumed:" + p["id"])
                if delivered:
                    reports.append(
                        {
                            "event": delivered["seq"],
                            "consumed": consumed["seq"] if consumed else None,
                            "text": text(p["body"]),
                        }
                    )
                    edge(row["seq"], delivered["seq"], "review assessment delivered")
        applied = next(
            (r for r in revisions if r["review"] in (row["subject"], "rv" + str(row["seq"]))), None
        )
        checkpoint = number("model-started:" + d["checkpoint_turn"])
        branch = branches.get(d["branch"])
        first = next(
            (
                m
                for m in models.values()
                if m["subject"] == d["branch"] and m["data"]["purpose"] == "agent"
            ),
            None,
        )
        prefix = None
        if branch and first:
            parent, child = (
                trace.object(branch["data"]["seed"]["request"]),
                trace.object(first["data"]["request"]),
            )
            prefix = {
                "instructions": parent.get("instructions") == child.get("instructions"),
                "tools": parent.get("tools") == child.get("tools"),
                "input": child.get("input", [])[: len(parent.get("input", []))]
                == parent.get("input", []),
            }
        state = (
            "Applied"
            if applied
            else "Report consumed"
            if any(r["consumed"] for r in reports)
            else "Report delivered"
            if reports
            else "Awaiting report"
        )
        entry = {
            "event": row["seq"],
            "id": "rv" + str(row["seq"]),
            "label": "Review " + str(ordinal),
            "owner": d["owner"],
            "branch": d["branch"],
            "path": d["path"],
            "base_revision": d["base_revision"],
            "proposed_status": d["task_status"],
            "state": state,
            "reports": [{k: v for k, v in r.items() if k != "text"} for r in reports],
            "applied": applied["event"] if applied else None,
            "checkpoint": checkpoint,
            "prefix": prefix,
            "first_call": first["seq"] if first else None,
        }
        entry["detail"] = detail(
            row,
            "Task proposal and delivered assessment",
            {
                **entry,
                "reason": d["arguments"]["reason"],
                "original_definition": text(d["base_source"]),
                "proposed_definition": text(d["proposed_source"]),
                "reports": reports,
            },
        )
        annotate(
            row,
            "reviews",
            entry["label"] + " · propose " + d["task_status"],
            [
                ["Owner", d["owner"]],
                ["Task", d["path"]],
                ["Base revision", d["base_revision"]],
                ["Recorded outcome", state],
            ],
        )
        if branch:
            edge(row["seq"], branch["seq"], "start historical reviewer")
            edge(checkpoint, branch["seq"], "inherit task-definition checkpoint")
            for lane in data["lanes"]:
                if lane["id"] == d["branch"]:
                    lane["label"] = entry["label"] + " · " + d["owner"]
        if applied:
            edge(row["seq"], applied["event"], "current owner applies exact reviewed proposal")
            for report in reports:
                edge(report["consumed"], applied["event"], "assessment consumed before application")
        if reports:
            end = next(r for r in rows if r["seq"] == reports[0]["event"])
            span(row, end, "reviews", entry["label"] + " · awaiting assessment", "Review lifecycle")
        reviews.append(entry)

    answers = []
    latest_answers = {r["subject"]: r["seq"] for r in trace.kinds["answer.proposed"]}
    for row in trace.kinds["answer.proposed"]:
        d = row["data"]
        ident = "answer" + str(row["seq"])
        assessments = []
        for assessment in trace.kinds["answer.assessed"]:
            a = assessment["data"]
            if a["draft"] != ident:
                continue
            assessments.append(
                {
                    "event": assessment["seq"],
                    "action": a["action"],
                    "text": text(a["assessment"]),
                    "assessed_findings": a.get("findings", d["findings"]),
                    "findings_text": text(a.get("findings", d["findings"])),
                    "delivered": number("message-delivered:" + a["message"]),
                    "consumed": number("message-consumed:" + a["message"]),
                }
            )
            annotate(assessment, "answers", ident + " · " + a["action"])
            edge(row["seq"], assessment["seq"], "assessment of exact candidate")
        delivered = keys.get("message-delivered:final_" + ident)
        package = keys.get("message-prepare:final_" + ident)
        exact = bool(
            package
            and text(package["data"]["body"])
            == "---\ntarget: user\nkind: answer\n---\n" + text(d["body"])
        )
        verdicts = [a for a in assessments if a["delivered"]]
        entry = {
            "event": row["seq"],
            "id": ident,
            "lead": d["lead"],
            "status": "Published"
            if delivered
            else "Superseded"
            if latest_answers[row["subject"]] != row["seq"]
            else verdicts[-1]["action"]
            if verdicts
            else "Awaiting review",
            "published": delivered["seq"] if delivered else None,
            "body_exact": exact,
            "assessments": [
                {k: v for k, v in a.items() if k not in ("text", "findings_text")}
                for a in assessments
            ],
        }
        entry["detail"] = detail(
            row,
            "Candidate, changes, findings and explicit assessments",
            {
                **entry,
                "body": text(d["body"]),
                "changes": text(d["changes"]),
                "findings": text(d["findings"]),
                "assessments": assessments,
            },
        )
        annotate(row, "answers", ident + " · proposed")
        if delivered:
            span(row, delivered, "answers", ident + " · review to publication", "Answer review")
            for assessment in verdicts:
                edge(
                    assessment["consumed"],
                    delivered["seq"],
                    "assessment consumed before publication",
                )
        answers.append(entry)

    cards = {}
    for row in trace.kinds["board.task"]:
        d = row["data"]
        card = cards.setdefault(d["id"], {"event": row["seq"], "history": []})
        card.update(
            {
                k: d.get(k)
                for k in (
                    "id",
                    "title",
                    "owner",
                    "origin",
                    "status",
                    "priority",
                    "priority_scale",
                    "version",
                    "worker",
                    "parents",
                    "question",
                    "expectations",
                    "decision",
                )
            }
        )
        card["latest"] = row["seq"]
        card["checkpoint"] = number("model-started:" + d["seed"]["turn"])
        card["history"].append(
            {
                "event": row["seq"],
                "status": d["status"],
                "version": d["version"],
                "decision": d.get("decision"),
            }
        )
        annotate(
            row,
            "board",
            d["id"] + " · " + d["status"],
            [["Question", d["title"]], ["Revision", d["version"]], ["Owner", d["owner"]]],
        )
    for card in cards.values():
        row = next(r for r in rows if r["seq"] == card["event"])
        submissions = []
        for submission in trace.kinds["board.submitted"]:
            d = submission["data"]
            if d["task"] != card["id"]:
                continue
            packet = keys.get("message-prepare:" + d["message"])
            consumed = keys.get("message-consumed:" + d["message"])
            submissions.append(
                {
                    "event": submission["seq"],
                    "version": d["version"],
                    "consultation": d["consultation"],
                    "consumed": consumed["seq"] if consumed else None,
                    "text": text(packet["data"]["body"]) if packet else "",
                    "followups": d.get("followups", []),
                    "followup_priority_scale": d.get("followup_priority_scale"),
                }
            )
            annotate(
                submission,
                "board",
                card["id"] + " · reviewed submission",
                [["Consultation", d["consultation"]]],
            )
            edge(row["seq"], submission["seq"], "investigation returned to lead")
        decisions = [
            {"event": r["seq"], **r["data"]}
            for r in trace.kinds["board.decided"]
            if r["subject"] == card["id"]
        ]
        card["submissions"] = [
            {k: v for k, v in s.items() if k not in ("text", "followups")} for s in submissions
        ]
        card["decisions"] = decisions
        card["detail"] = detail(
            row,
            "Investigation definition, reports and lead decisions",
            {**card, "submissions": submissions},
        )
        for decision in decisions:
            event = next(r for r in rows if r["seq"] == decision["event"])
            annotate(
                event,
                "board",
                card["id"] + " · lead " + decision["action"],
                [["Reason", decision["reason"]]],
            )
            edge(row["seq"], event["seq"], "current lead decision")

    for ordinal, row in enumerate(trace.kinds["board.consult_requested"], 1):
        d = row["data"]
        reports = []
        for message in trace.kinds["message.prepared"]:
            p = message["data"]
            delivered = keys.get("message-delivered:" + p["id"])
            if (
                p["sender"] != d["branch"]
                or p["recipient"] != d["requester"]
                or p["kind"] != "message"
                or not delivered
            ):
                continue
            consumed = keys.get("message-consumed:" + p["id"])
            reports.append(
                {
                    "event": delivered["seq"],
                    "consumed": consumed["seq"] if consumed else None,
                    "text": text(p["body"]),
                }
            )
            edge(row["seq"], delivered["seq"], "historical consultation delivered")
        first = next(
            (
                m
                for m in models.values()
                if m["subject"] == d["branch"] and m["data"]["purpose"] == "agent"
            ),
            None,
        )
        prefix = None
        if first:
            before, after = (
                trace.object(d["seed"]["request"]),
                trace.object(first["data"]["request"]),
            )
            prefix = {
                "instructions": before.get("instructions") == after.get("instructions"),
                "tools": before.get("tools") == after.get("tools"),
                "input": after.get("input", [])[: len(before.get("input", []))]
                == before.get("input", []),
            }
        ident = "consult" + str(row["seq"])
        submitted = next(
            (r for r in trace.kinds["board.submitted"] if r["data"]["consultation"] == ident), None
        )
        state = (
            "Included in submission"
            if submitted
            else "Report consumed"
            if any(r["consumed"] for r in reports)
            else "Report delivered"
            if reports
            else "Awaiting report"
        )
        entry = {
            "event": row["seq"],
            "id": ident,
            "label": "Consultation " + str(ordinal),
            "owner": d["owner"],
            "requester": d["requester"],
            "branch": d["branch"],
            "path": d["task"],
            "base_revision": str(d["version"]),
            "proposed_status": d["anchor"] + " perspective",
            "state": state,
            "reports": [{k: v for k, v in r.items() if k != "text"} for r in reports],
            "applied": submitted["seq"] if submitted else None,
            "checkpoint": number("model-started:" + d["seed"]["turn"]),
            "prefix": prefix,
            "first_call": first["seq"] if first else None,
        }
        entry["detail"] = detail(
            row,
            "Historical consultation and original assessment",
            {**entry, "reason": text(d["assignment"]), "reports": reports},
        )
        annotate(
            row,
            "reviews",
            entry["label"] + " · " + d["task"],
            [["Anchor", d["anchor"]], ["Requester", d["requester"]], ["Outcome", state]],
        )
        edge(entry["checkpoint"], row["seq"], "revisit historical perspective")
        if first:
            edge(row["seq"], first["seq"], "start historical consultation")
        if submitted:
            edge(row["seq"], submitted["seq"], "preserve original assessment in handoff")
        if reports:
            end = next(r for r in rows if r["seq"] == reports[0]["event"])
            span(row, end, "reviews", ident + " · awaiting assessment", "Historical consultation")
        reviews.append(entry)

    recalls = []
    for row in trace.kinds["memory.recall_started"]:
        d = row["data"]
        end = keys.get("memory-recall-completed:" + d["job"])
        result = trace.object(end["data"]["result"]) if end else {}
        ids = result.get("selector_calls", [])
        purchases = [models[i] for i in ids if i in models]
        entry = {
            "event": row["seq"],
            "end": end["seq"] if end else None,
            "owner": row["subject"],
            "query": d["query"],
            "status": "partial"
            if end and (result.get("warnings") or result.get("omitted"))
            else "completed"
            if end
            else "unfinished",
            "purchases": len(purchases),
            "cache_hits": result.get("cache_hits", 0),
            "tokens": result.get("tokens"),
            "selected": result.get("selected", []),
            "warnings": result.get("warnings", []),
            "omitted": result.get("omitted", []),
        }
        entry["detail"] = detail(
            row, "Recall coverage and saved content", {**entry, "content": result.get("text", "")}
        )
        annotate(
            row,
            "recall",
            "Recall · "
            + (
                "reused saved selection"
                if end and result.get("cache_hits")
                else "local results"
                if end and not purchases
                else "select memory"
            ),
            [
                ["New model purchases", len(purchases)],
                ["Reused shards", entry["cache_hits"]],
                ["Returned tokens", entry["tokens"]],
            ],
        )
        for purchase in purchases:
            edge(row["seq"], purchase["seq"], "commission stateless memory selection")
        span(row, end, "recall", "Memory recall", "Recall operation")
        recalls.append(entry)

    handovers = []
    for row in trace.kinds["context.shadow_started"]:
        d = row["data"]
        checked = keys.get("shadow-checked:" + d["id"])
        promoted = keys.get("shadow-promoted:" + d["id"])
        rejected = keys.get("shadow-rejected:" + d["id"])
        entry = {
            "event": row["seq"],
            "owner": row["subject"],
            "before": d["trigger_tokens"],
            "candidate": d["candidate_tokens"],
            "after": promoted["data"]["working_tokens"] if promoted else None,
            "status": "promoted"
            if promoted
            else "rejected"
            if rejected
            else "checked"
            if checked
            else "checking",
            "check": checked["seq"] if checked else None,
            "promotion": promoted["seq"] if promoted else None,
            "base_through": d["base_through"],
            "retired_through": promoted["data"]["retired_through"] if promoted else None,
        }
        entry["detail"] = detail(
            row,
            "Context handover assessment",
            {
                **entry,
                "assessment": text(checked["data"].get("assessment")) if checked else "",
                "rejection": rejected["data"] if rejected else None,
                "measurement": "Working-history estimate, excluding shared request instructions/tool schemas. Control outputs never execute actions.",
            },
        )
        for event in (row, checked, promoted, rejected):
            if event:
                annotate(
                    event,
                    "handover",
                    "Context handover · " + (entry["status"] if event != row else "started"),
                    [
                        ["Owner", entry["owner"]],
                        ["Before working tokens", entry["before"]],
                        ["Candidate tokens", entry["candidate"]],
                        ["Adopted tokens", entry["after"]],
                    ],
                )
        for suffix in ("_probe", "_alignment"):
            edge(
                row["seq"],
                number("model-started:" + d["id"] + suffix),
                "read-only continuity check",
            )
        edge(
            number(checked["data"]["approval"]) if checked else None,
            entry["check"],
            "owner alignment assessment",
        )
        edge(entry["check"], entry["promotion"], "checked context adopted after catch-up")
        span(row, promoted or rejected, "handover", "Checked context handover", "Context handover")
        handovers.append(entry)

    for row in trace.kinds["memory.git_started"]:
        end = keys.get(row["key"].removesuffix(":started"))
        annotate(row, "revisions", "Git mirror · started")
        if end:
            annotate(end, "revisions", "Git mirror · recorded")
        span(row, end, "revisions", "Record memory revision in Git", "Memory Git write", "tool")
    for row in trace.kinds["message.prepared"]:
        if row["data"].get("metadata", {}).get("missing_review_report"):
            annotate(
                row,
                "reviews",
                "Missing final report · repair requested",
                [["Reviewer", row["data"]["recipient"]]],
            )

    # Session pauses come only from explicit run records; idle bubbles are never inferred as operator downtime.
    sessions = sorted(
        (micros(r["started"]), micros(r["ended"])) for r in metadata.get("sessions", [])
    )
    if any(b < a for a, b in sessions):
        raise ValueError("Session end precedes its start")
    sessions = union(sessions)
    pauses = []
    gaps = [(a, b) for (_, a), (b, _) in zip(sessions, sessions[1:])]
    # Opt in only when the session manifest covers the entire recording. A partial
    # manifest must not turn unlisted earlier execution into apparent setup time.
    if metadata.get("sessions_complete") and sessions and trace.first < sessions[0][0]:
        gaps.insert(0, (trace.first, sessions[0][0]))
    for a, b in gaps:
        if b <= a:
            continue
        if any(
            s["k"] == "model" and trace.first + s["u"] < b and trace.first + s["v"] > a
            for s in data["spans"]
        ):
            raise ValueError("Declared runner pause overlaps a recorded model request")
        pauses.append({"start": a - trace.first, "end": b - trace.first, "seconds": (b - a) / 1e6})
    data["pauses"] = pauses
    full = data["views"]["full"]
    full.update(
        label="All sessions",
        brief=metadata.get("description")
        or "Recorded memory, historical reviews, recalls and context handovers. Lifecycle envelopes include asynchronous waiting.",
    )
    stages = {"full": full} if trace.kinds["evaluation.stage_started"] else dict(data["views"])
    for row in trace.kinds["evaluation.stage_started"]:
        end = next(
            (
                r
                for r in trace.kinds["evaluation.stage_completed"]
                if r["subject"] == row["subject"]
            ),
            None,
        )
        if end:
            stages[row["subject"]] = {
                **full,
                "label": row["subject"].replace("-", " ").capitalize(),
                "lo": row["us"] - trace.first,
                "hi": end["us"] - trace.first,
                "start": row["at"],
                "end": end["at"],
                "firstReceipt": row["seq"],
                "lastReceipt": end["seq"],
                "initial": row["seq"],
                "brief": "Recorded evaluation stage: " + row["subject"],
                "landmarks": [],
            }
    full["landmarks"] = (
        [[c["event"], c["id"] + " · " + c["title"]] for c in cards.values()]
        + [[r["event"], r["label"]] for r in reviews]
        + [[r["event"], r["revision"] + " · memory change"] for r in revisions]
        + [[r["event"], "Recall · " + str(r["purchases"]) + " new calls"] for r in recalls]
        + [[r["event"], "Context handover"] for r in handovers]
    )
    labels = {lane["id"]: lane["label"] for lane in data["lanes"]}
    for call in calls:
        call["actor"] = labels.get(call["scope"], call["scope"])
    data.update(views=stages, edges=[list(e) for e in sorted(edges)], viewer="v4.2")
    data["v42"] = public(
        {
            "title": metadata.get("title") or "Memory & historical reviews",
            "description": full["brief"],
            "calls": calls,
            "revisions": revisions,
            "reviews": reviews,
            "answers": answers,
            "board": list(cards.values()),
            "recalls": recalls,
            "handovers": handovers,
            "summary": {
                "models": len(models),
                "completed": len(completed),
                "failed": len(failed),
                "unsettled": len(models.keys() - completed.keys() - failed.keys()),
                "input": input_tokens,
                "cached": cached_tokens,
                "output": output_tokens,
                "usage_reported": reported,
                "owner_input": sum(
                    c["input"] or 0
                    for c in calls
                    if c["profile"] in ("astra", "sol") and c["purpose"] == "agent"
                ),
                "owner_cached": sum(
                    c["cached"] or 0
                    for c in calls
                    if c["profile"] in ("astra", "sol") and c["purpose"] == "agent"
                ),
                "board_cards": len(cards),
                "consultations": len(trace.kinds["board.consult_requested"]),
                "tools": dict(Counter(j["status"] for j in trace.jobs.values())),
                "elapsed_seconds": (trace.last - trace.first) / 1e6,
                "active_seconds": sum(b - a for a, b in sessions) / 1e6 if sessions else None,
                "pause_seconds": sum(p["seconds"] for p in pauses),
                "sessions": len(sessions),
                "profiles": dict(Counter(r["data"].get("profile") for r in models.values())),
            },
        },
        roots,
    )
    return data
