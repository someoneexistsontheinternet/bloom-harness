INTERACTIVE = True


async def run(tool, question: str):
    """Start a focused independent investigation from your exact current decision input, under your own identity and current delegation policy. Give the question, useful evidence, work retained elsewhere and a useful return condition. Use this as new substantial questions emerge; it may share an explain_self batch with your own independent tools. Creation returns a handle immediately and later findings reach your inbox. This does not create a persistent Sol."""
    return await tool.request("fork_self", question=question)
