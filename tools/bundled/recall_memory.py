async def run(tool, query: str, include_owners: list[str] | None = None):
    """Retrieve relevant saved tasks, verbatim exchanges, private entity notes and lessons. Use a concrete question when earlier work may matter. Stateless Luna selects from a scoped catalog in parallel; local trace search also contributes exact matches. Identical completed selections are reused. Timeouts return partial coverage and receipts, never an automatic retry. Astra may explicitly include Sol operational task histories; private Sol profiles and lessons stay with their owner."""
    arguments = {"query": query}
    if include_owners is not None:
        arguments["include_owners"] = include_owners
    return await tool.request("recall_memory", **arguments)
