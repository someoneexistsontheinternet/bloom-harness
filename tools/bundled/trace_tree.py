INTERACTIVE = True


async def run(tool, owner: str | None = None, root_turn: str | None = None, limit: int = 50):
    """List recorded turns/checkpoint handles and their branch ancestry. Default to your own identity; the coordinator may inspect specialist operational trees. root_turn focuses on a saved checkpoint and descendants. The response states total/shown counts; use trace_search to locate older work."""
    return await tool.request(
        "trace", operation="tree", owner=owner, root_turn=root_turn, limit=limit
    )
