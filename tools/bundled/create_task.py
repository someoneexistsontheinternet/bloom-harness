from typing import Literal

NAMED_PRIORITIES = True
NOTIFY_ON_SUCCESS = False


async def run(
    tool,
    title: str,
    question: str,
    expectations: str = "",
    priority: Literal["critical", "high", "normal", "low"] = "normal",
    parents: list[str] | None = None,
    launch: bool = True,
):
    """Create a lead-owned investigation card and normally launch its history-preserving worker now. Describe the question/purpose and useful expectations/tests. Priority, highest first: critical = blocks an essential requirement or consequential decision; high = likely to materially change the answer or next decision; normal = useful supporting investigation (default); low = optional refinement. Use these names, never numeric scores or P-levels. Priority orders the board, not execution gates or message urgency. Parents link earlier cards as context, not a wait barrier. launch=False records a backlog lead. Emit independent create_task calls together; the lead keeps investigating. Only the continuous coordinator and persistent specialist leads create tasks."""
    return await tool.request(
        "board",
        title=title,
        question=question,
        expectations=expectations,
        priority=priority,
        parents=parents,
        launch=launch,
    )
