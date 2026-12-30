INTERACTIVE = True


async def run(
    tool,
    path: str,
    proposed_text: str,
    reason: str,
    evidence: list[str] | None = None,
    task_status: str | None = None,
    task_summary: str | None = None,
    expected_revision: str | None = None,
):
    """Ask your earlier task-defining context to assess completion or a meaningful L1 revision. Supply the exact proposed Markdown, the new evidence/changed instructions and why the change may make sense. evidence contains saved source/trace handles or owner-relative files. The packet also includes this task's delivered answer and later user updates already known to you, when available; delivery is not proof of completion. A historical fork without an inbox controller returns an ordinary report while you continue working. You then decide and apply the exact proposal with edit_file(review_id=...). This does not edit the board or block other reports. New task definitions can be written directly with edit_file."""
    arguments = {"path": path, "proposed_text": proposed_text, "reason": reason}
    arguments.update(
        {
            key: value
            for key, value in {
                "evidence": evidence,
                "task_status": task_status,
                "task_summary": task_summary,
                "expected_revision": expected_revision,
            }.items()
            if value is not None
        }
    )
    return await tool.request("review_task", **arguments)
