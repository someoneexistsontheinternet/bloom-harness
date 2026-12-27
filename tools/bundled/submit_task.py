HANDLES_MESSAGE = True
NOTIFY_ON_SUCCESS = False


async def run(
    tool,
    task_id: str,
    consultation_id: str,
    followups: list[dict] | None = None,
    evidence: list[str] | None = None,
):
    """Submit the assigned worker's completed findings after consuming its historical assessment. Write the report in this same response's final field: findings, qualifications/disagreements, useful spillover and advice to the lead. The original assessment is attached unchanged. Each optional followup needs question and may include title, expectations, priority and why; these are proposals, not launched tasks. Evidence lists saved readings/files. The current lead decides acceptance/revision. Preliminary updates use ordinary final messages/send_message."""
    return await tool.request(
        "board",
        task_id=task_id,
        consultation_id=consultation_id,
        followups=followups,
        evidence=evidence,
    )
