import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory import Records
from test_models_context import Scripted
from test_task_memory_scopes import team


def previous(record, revision="m100"):
    return {**record, "revision": revision}


def test_record_creator_editor_and_responsible_are_distinct_and_content_is_markdown(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        records = Records(loop.store)
        first = records.prepare(
            lead,
            "lead",
            task,
            {
                "title": "Check the qualification",
                "details": "Read the source.\n\n## A useful subsection\n\nKeep this exact Markdown.",
                "criteria": "Resolve the stated condition, or retain its limit.",
                "responsible": "peer",
            },
            operation="create",
        )
        updated = records.prepare(
            astra, "lead", task, {"status": "blocked"}, operation="review", previous=previous(first)
        )
        meta, body = records.parse(updated["text"])
        assert meta["created_by"] == "lead" and meta["edited_by"] == "astra"
        assert meta["responsible"] == "peer" and meta["previous"] == "m100"
        assert meta["status"] == "blocked" and meta["id"] == first["id"]
        assert "## A useful subsection" in body and "Keep this exact Markdown." in body
        assert "content" not in meta
        assert not loop.store.events("memory.published")
        assert (
            records.prepare(
                astra,
                "lead",
                task,
                {"status": "blocked"},
                operation="review",
                previous=previous(first),
            )
            == updated
        )
    finally:
        loop.store.close()


def test_completed_child_keeps_parent_obligation_and_claim_support_intact(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        records = Records(loop.store)
        parent = records.prepare(
            lead,
            "lead",
            task,
            {
                "title": "Answer the whole question",
                "details": "Two mechanisms remain.",
                "criteria": "Account for both mechanisms.",
            },
            operation="parent",
        )
        child = records.prepare(
            peer,
            "lead",
            task,
            {
                "title": "Verify the first mechanism",
                "details": "Inspect its original source.",
                "criteria": "Check the stated condition.",
                "parent": parent["id"],
            },
            operation="child",
        )
        done = records.prepare(
            peer,
            "lead",
            task,
            {"status": "done", "details": "First mechanism supported; second is still open."},
            operation="done",
            previous=previous(child),
        )
        claim = records.prepare(
            peer,
            "lead",
            task,
            {
                "kind": "claim",
                "title": "Conditional inference",
                "details": "The first mechanism can apply.",
                "justification": "Source r123, lines 4–9; only if its condition holds.",
                "status": "supported",
                "related": [child["id"], parent["id"]],
            },
            operation="claim",
        )
        assert records.parse(parent["text"])[0]["status"] == "open"
        assert records.parse(done["text"])[0]["status"] == "done"
        assert "second is still open" in done["text"]
        assert "only if its condition holds" in claim["text"]
        disputed = records.prepare(
            astra,
            "lead",
            task,
            {"status": "contested", "justification": "r123 supports only a narrower setting."},
            operation="contest",
            previous=previous(claim),
        )
        assert records.parse(disputed["text"])[0]["created_by"] == "peer"
        assert "narrower setting" in disputed["text"]
        assert "only if its condition holds" in claim["text"]  # Original remains intact.
    finally:
        loop.store.close()


@pytest.mark.parametrize("field", ["author", "created_by", "edited_by", "previous", "edit"])
def test_caller_cannot_supply_attribution_fields(tmp_path, field):
    loop = Loop(tmp_path, Scripted())
    try:
        _, lead, _, task = team(loop)
        with pytest.raises(ValueError, match="author or revision"):
            Records(loop.store).prepare(
                lead,
                "lead",
                task,
                {"title": "Task", "details": "Detail", "criteria": "Criterion", field: "astra"},
                operation="invalid",
            )
        assert not loop.store.events("memory.record_prepared")
    finally:
        loop.store.close()


def test_record_requires_known_responsibility_and_valid_task_scope(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, peer, task = team(loop)
        loop.agents.create("other", "sol", "Other work", principal=astra)
        record = {"title": "Task", "details": "Detail", "criteria": "Criterion"}
        with pytest.raises(PermissionError):
            Records(loop.store).prepare(
                lead, "lead", task, {**record, "responsible": "other"}, operation="unassigned"
            )
        with pytest.raises(PermissionError):
            Records(loop.store).prepare(
                Actor("other"), "lead", task, record, operation="out-of-scope"
            )
        with pytest.raises(ValueError, match="needs criteria"):
            Records(loop.store).prepare(
                peer, "lead", task, {"title": "Task", "details": "Detail"}, operation="incomplete"
            )
    finally:
        loop.store.close()


def test_changed_previous_authorship_is_not_adopted_as_original_history(tmp_path):
    loop = Loop(tmp_path, Scripted())
    try:
        astra, lead, _, task = team(loop)
        records = Records(loop.store)
        record = records.prepare(
            lead,
            "lead",
            task,
            {"title": "Task", "details": "Detail", "criteria": "Criterion"},
            operation="first",
        )
        altered = previous(record)
        altered["text"] = altered["text"].replace("created_by: lead", "created_by: astra")
        with pytest.raises(ValueError, match="differs from its attributed edit"):
            records.prepare(
                astra,
                "lead",
                task,
                {"status": "done"},
                operation="changed-history",
                previous=altered,
            )
        assert len(loop.store.events("memory.record_prepared")) == 1
    finally:
        loop.store.close()
