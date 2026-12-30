INTERACTIVE = True


async def run(tool, query: str, owner: str | None = None, limit: int = 15):
    """Search original messages, public action explanations, saved memory revisions and tool-result text without inference. Results are historical trace handles, not proof a conclusion remains current. The coordinator's cross-specialist view excludes private memory and native requests."""
    return await tool.request("trace", operation="search", query=query, owner=owner, limit=limit)
