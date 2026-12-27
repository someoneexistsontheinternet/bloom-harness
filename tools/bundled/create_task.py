NOTIFY_ON_SUCCESS = False


async def run(
    tool,
    title: str,
    question: str,
    expectations: str = "",
    priority: int = 0,
    parents: list[str] | None = None,
    launch: bool = True,
):
    """Create a lead-owned investigation card and normally launch its history-preserving worker now. Describe the question/purpose and useful expectations/tests. Higher priority sorts first; parents link earlier cards as context, not a wait barrier. launch=False records a backlog lead. Emit independent create_task calls together; the lead keeps investigating. Only persistent Astra/Sol leads create tasks."""
    return await tool.request(
        "board",
        title=title,
        question=question,
        expectations=expectations,
        priority=priority,
        parents=parents,
        launch=launch,
    )
