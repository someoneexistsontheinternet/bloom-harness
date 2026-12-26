INTERACTIVE = True
NOTIFY_ON_SUCCESS = False


async def run(tool, reason: str = "This temporary assignment is complete"):
    """Explicitly finish your temporary branch after its useful report. Put the report in the final field of this response when needed. Retirement waits for actual delivery and jobs to settle. A normal final message alone never retires you. Later genuine messages can reactivate the same branch. Persistent owners cannot use this action."""
    return await tool.request("finish_branch", reason=reason)
