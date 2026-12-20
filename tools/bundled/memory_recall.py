async def run(tool, task: str, query: str | None = None):
    """Retrieve saved L2 notes for an assigned task. Task entry already starts an initial recall. Supply a focused query for additional recall; independent queries and owners can use Luna concurrently. Identical queries over unchanged notes reuse their result across forks and restart. Each selection has bounded input/output/time; no retries or polling. This does no new research. Read linked L3 details with memory when useful."""
    return await tool.request("memory_recall", task=task, query=query)
