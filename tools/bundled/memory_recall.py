async def run(tool, task: str):
    """Retrieve saved L2 notes for an assigned task. Task entry already starts this once; later calls and forks reuse it. Local lookup uses current qualified notes, with at most one stateless Luna selection across the whole task. This does no new research. Read linked L3 details with memory when useful."""
    return await tool.request("memory_recall", task=task)
