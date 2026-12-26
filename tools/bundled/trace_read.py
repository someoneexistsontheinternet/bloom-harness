INTERACTIVE = True


async def run(tool, target: str, form: str = "summary", owner: str | None = None):
    """Read a trace/checkpoint returned by trace_tree or trace_search. summary returns the recorded explanation/final or original contribution. raw publishes an exact native-history artifact for read_file; it is available only within your identity because prompts contain private memory. No hidden model call."""
    return await tool.request("trace", operation="read", target=target, form=form, owner=owner)
