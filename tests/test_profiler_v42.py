from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

import pytest

from bloom41.store import Store
from test_profiler import fixture_trace, profiler


def v42_fixture(tmp_path, monkeypatch):
    workspace, run, _ = fixture_trace(tmp_path, monkeypatch)
    store = Store(workspace)
    base = datetime(2026, 11, 26, tzinfo=timezone.utc)

    def event(at, kind, subject, data, key):
        monkeypatch.setattr("bloom41.store.now", lambda: (base + timedelta(seconds=at)).isoformat())
        return store.event(kind, subject, data, key=key)

    before = store.put("# Release\nKeyboard and screen-reader checks required.\n", "text/markdown")
    after = store.put(
        "# Release\nKeyboard release approved; screen-reader work deferred.\n", "text/markdown"
    )
    task = {
        "task_id": "fixture-question",
        "owner": "astra",
        "path": "memory/L1/release.md",
        "status": "active",
        "checkpoint_turn": "t1",
        "original_checkpoint": "t1",
    }
    revision = event(
        6,
        "memory.accepted",
        "astra",
        {
            "path": task["path"],
            "source": before,
            "previous": None,
            "editor": "astra",
            "approval_turn": "t1",
            "approval_job": "write",
            "task": task,
        },
        "memory-1",
    )
    request = store.by_key("model-started:t1")["data"]["request"]
    review = event(
        6.2,
        "task.review_requested",
        "review-one",
        {
            "owner": "astra",
            "branch": "branch-one",
            "path": task["path"],
            "base_revision": "v" + str(revision["seq"]),
            "task_status": "completed",
            "checkpoint_turn": "t1",
            "arguments": {"reason": "Later authorized requirement change"},
            "base_source": before,
            "proposed_source": after,
        },
        "review-one",
    )
    event(
        6.3,
        "branch.created",
        "branch-one",
        {
            "owner": "astra",
            "parent_scope": "astra",
            "question": "Review the changed requirement",
            "seed": {"request": request, "turn": "t1"},
            "review_id": "review-one",
            "terra": False,
        },
        "branch-one",
    )
    event(
        6.4,
        "model.started",
        "branch-one",
        {
            "id": "review-turn",
            "profile": "astra",
            "purpose": "agent",
            "input_estimate": 100,
            "request": request,
        },
        "model-started:review-turn",
    )
    response = store.put(
        {
            "output": [
                {
                    "type": "message",
                    "phase": "final_answer",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "Accept the narrowed scope; preserve the follow-up.",
                        }
                    ],
                }
            ]
        }
    )
    event(
        6.8,
        "model.completed",
        "branch-one",
        {"id": "review-turn", "response": response},
        "model-completed:review-turn",
    )
    report = {
        "id": "review-report",
        "sender": "branch-one",
        "recipient": "astra",
        "kind": "message",
        "metadata": {},
        "body": store.put(
            "The scope change is supported; the deferred check is still untested.", "text/plain"
        ),
    }
    event(6.9, "message.prepared", report["id"], report, "message-prepare:review-report")
    delivered = event(7, "message.delivered", report["id"], {}, "message-delivered:review-report")
    consumed = event(
        7.1,
        "message.consumed",
        report["id"],
        {"turn": "after-review"},
        "message-consumed:review-report",
    )
    applied = event(
        7.2,
        "memory.accepted",
        "astra",
        {
            "path": task["path"],
            "source": after,
            "previous": before["sha256"],
            "editor": "astra",
            "approval_turn": "t1",
            "approval_job": "write2",
            "task": {**task, "status": "completed", "review_id": "rv" + str(review["seq"])},
        },
        "memory-2",
    )
    for n in (1, 2):
        event(
            8 + n / 10,
            "memory.recall_started",
            "astra",
            {"job": "recall" + str(n), "query": "Which check remains outstanding?"},
            "memory-recall:recall" + str(n),
        )
        if n == 1:
            event(
                8.11,
                "model.started",
                "astra",
                {
                    "id": "recall-call",
                    "profile": "luna",
                    "purpose": "memory_recall",
                    "input_estimate": 1000,
                    "request": request,
                },
                "model-started:recall-call",
            )
            event(
                8.15,
                "model.completed",
                "astra",
                {
                    "id": "recall-call",
                    "response": response,
                    "usage": {
                        "input_tokens": 1000,
                        "input_tokens_details": {"cached_tokens": 600},
                        "output_tokens": 30,
                    },
                },
                "model-completed:recall-call",
            )
        result = store.put(
            {
                "selector_calls": ["recall-call"] if n == 1 else [],
                "cache_hits": n - 1,
                "tokens": 40,
                "selected": ["task1"],
                "text": "Screen-reader check remains untested.",
            }
        )
        event(
            8.16 if n == 1 else 8.21,
            "memory.recall_completed",
            "astra",
            {"job": "recall" + str(n), "result": result},
            "memory-recall-completed:recall" + str(n),
        )
    event(
        9,
        "context.shadow_started",
        "astra",
        {"id": "handover", "trigger_tokens": 18000, "candidate_tokens": 6000, "base_through": 12},
        "shadow-started:handover",
    )
    check = event(
        9.2,
        "context.shadow_checked",
        "astra",
        {
            "id": "handover",
            "approval": "model-completed:t1",
            "assessment": store.put(
                "The revised goal and unfinished check are retained.", "text/plain"
            ),
        },
        "shadow-checked:handover",
    )
    promote = event(
        9.3,
        "context.shadow_promoted",
        "astra",
        {"id": "handover", "working_tokens": 6100, "retired_through": 24},
        "shadow-promoted:handover",
    )
    store.close()
    return (
        workspace,
        run,
        {
            "revision": revision,
            "review": review,
            "delivered": delivered,
            "consumed": consumed,
            "applied": applied,
            "check": check,
            "promote": promote,
        },
    )


def test_v42_links_exact_revisions_reports_reuse_and_handover_without_changing_originals(
    tmp_path, monkeypatch
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from build_profiler_site import build

    workspace, run, receipts = v42_fixture(tmp_path, monkeypatch)
    original = hashlib.sha256((workspace / "index.sqlite3").read_bytes()).hexdigest()
    out = tmp_path / "site"
    data, audit = build(
        profiler.Trace(workspace, run).build(),
        out,
        template="v42",
        metadata={
            "title": "A controlled trial",
            "sessions": [
                {"started": "2026-11-26T00:00:00+00:00", "ended": "2026-11-26T00:00:05.1+00:00"},
                {"started": "2026-11-26T00:00:06+00:00", "ended": "2026-11-26T00:00:09.3+00:00"},
            ],
        },
    )
    v = data["v42"]
    assert v["title"] == "A controlled trial"
    assert v["summary"]["pause_seconds"] == pytest.approx(0.9)
    assert v["summary"]["active_seconds"] == pytest.approx(8.4)
    assert v["summary"]["cached"] == 600
    assert v["summary"]["usage_reported"] == 1  # Missing usage must not become a cache-miss claim.
    assert len(v["calls"]) == 4 and len(data["pauses"]) == 1
    review = v["reviews"][0]
    assert review["state"] == "Applied" and review["applied"] == receipts["applied"]["seq"]
    assert all(review["prefix"].values())
    assert [r["purchases"] for r in v["recalls"]] == [1, 0]
    assert [r["cache_hits"] for r in v["recalls"]] == [0, 1]
    assert v["handovers"][0]["after"] == 6100
    assert any(
        edge[:2] == [receipts["consumed"]["seq"], receipts["applied"]["seq"]]
        for edge in data["edges"]
    )
    changed = json.loads((out / v["revisions"][1]["detail"]).read_text())
    assert "-Keyboard and screen-reader" in changed["diff"]
    assert "+Keyboard release approved" in changed["diff"]
    report = json.loads((out / review["detail"]).read_text())
    assert "still untested" in report["reports"][0]["text"]
    assert all((out / path).exists() for event in data["events"] for _, path in event["details"])
    assert audit["template"] == "v42"
    assert audit["spans"] == len(data["spans"]) and audit["links"] == len(data["edges"])
    assert "v4.2 trace" in (out / "v41.html").read_text()
    assert (out / "v41-chrome-trace.json").exists()
    chrome = json.loads((out / "v41-chrome-trace.json").read_text())["traceEvents"]
    assert any(e.get("args", {}).get("receipt") == receipts["applied"]["seq"] for e in chrome)
    assert any(e.get("cat") == "Explicit run-session gap" for e in chrome)
    rendered = "".join(p.read_text() for p in (out / "v41-details").glob("*.json"))
    assert "private fixture" not in rendered and "fixture-key" not in rendered
    assert hashlib.sha256((workspace / "index.sqlite3").read_bytes()).hexdigest() == original


def test_v42_without_run_records_does_not_label_idle_gaps_as_operator_pauses(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from build_profiler_site import build

    workspace, run, _ = v42_fixture(tmp_path, monkeypatch)
    data, _ = build(profiler.Trace(workspace, run).build(), tmp_path / "site", template="v42")
    assert not data["pauses"]
    assert data["v42"]["summary"]["active_seconds"] is None
    assert set(data["views"]) == {
        "full",
        *(c["id"] for c in profiler.Trace(workspace, run).build().cases),
    }
    assert {e["n"] for e in data["events"] if not e.get("derived")} == {
        e["seq"] for e in profiler.Trace(workspace, run).events
    }


def test_v42_rejects_a_declared_pause_overlapping_recorded_inference(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from build_profiler_site import build

    workspace, run, _ = v42_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="overlaps a recorded"):
        build(
            profiler.Trace(workspace, run).build(),
            tmp_path / "site",
            template="v42",
            metadata={
                "sessions": [
                    {
                        "started": "2026-11-26T00:00:00+00:00",
                        "ended": "2026-11-26T00:00:01.3+00:00",
                    },
                    {"started": "2026-11-26T00:00:02+00:00", "ended": "2026-11-26T00:00:10+00:00"},
                ]
            },
        )


@pytest.mark.parametrize("complete", [False, True])
def test_v42_leading_setup_requires_a_complete_session_manifest(tmp_path, monkeypatch, complete):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from build_profiler_site import build

    workspace, run, _ = v42_fixture(tmp_path, monkeypatch)
    data, _ = build(
        profiler.Trace(workspace, run).build(),
        tmp_path / "site",
        template="v42",
        metadata={
            "sessions_complete": complete,
            "sessions": [
                {"started": "2026-11-26T00:00:01+00:00", "ended": "2026-11-26T00:00:10+00:00"}
            ],
        },
    )
    assert data["v42"]["summary"]["pause_seconds"] == (1 if complete else 0)
    assert len(data["pauses"]) == int(complete)
