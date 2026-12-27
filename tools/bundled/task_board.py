INTERACTIVE = True


async def run(tool, task_id: str | None = None, owner: str | None = None):
    """Read the operational investigation board without inference. A task_id expands its accepted definition; otherwise list cards by priority. Defaults to your persistent owner; Astra can inspect Sol boards. Memory profiles and raw native prompts are not exposed."""
    return await tool.request("board", task_id=task_id, owner=owner)
