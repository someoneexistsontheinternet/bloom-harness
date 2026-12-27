NOTIFY_ON_SUCCESS = False


async def run(
    tool,
    task_id: str,
    question: str,
    evidence: list[str] | None = None,
    checkpoint: str = "assignment",
):
    """Ask a historical self to assess your current interpretation, actual tests, missed alternatives or proposed scope change. State that view and question explicitly; evidence lists saved readings/files. assignment selects the lead's task-author checkpoint; start selects the worker's first input. The consultant receives later directions and reports to you. Continue useful work, or set explain_self.wait=true while awaiting its assessment. No recursive research delegation."""
    return await tool.request(
        "board", task_id=task_id, question=question, evidence=evidence, checkpoint=checkpoint
    )
