NAMED_PRIORITIES = True
HANDLES_MESSAGE = True
NOTIFY_ON_SUCCESS = False


async def run(
    tool,
    task_id: str,
    consultation_id: str | None = None,
    followups: list[dict] | None = None,
    evidence: list[str] | None = None,
):
    """Submit the assigned worker's findings after consuming its historical assessment. Omit consultation_id to use the latest consumed assessment for this task revision; its report also displays the ID. Write the report in the final field: findings, qualifications/disagreements, useful spillover and advice to the lead. If this response contains only the tool call, preparation persists: write the report in your next final response without repeating submit_task. The original assessment is attached unchanged. Each optional followup needs question and may include title, expectations, priority and why; these are proposals, not launched tasks. Follow-up priority uses create_task's named levels: critical, high, normal (default), low, in that order; numbers and P-levels are invalid. Evidence lists saved readings/files. The current lead decides acceptance/revision. Preliminary updates use ordinary final messages/send_message."""
    return await tool.request(
        "board",
        task_id=task_id,
        consultation_id=consultation_id,
        followups=followups,
        evidence=evidence,
    )
