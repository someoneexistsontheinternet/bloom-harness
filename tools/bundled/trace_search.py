INTERACTIVE = True


async def run(tool, query: str, owner: str | None = None, limit: int = 15):
    """Search original messages, public action explanations, saved memory revisions and tool-result text without inference. Results are historical trace handles, not proof a conclusion remains current. Astra's cross-Sol view excludes private memory and native requests."""
    return await tool.request("trace", operation="search", query=query, owner=owner, limit=limit)
