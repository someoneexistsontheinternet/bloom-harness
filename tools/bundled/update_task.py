from typing import Literal

NAMED_PRIORITIES = True
NOTIFY_ON_SUCCESS = False


async def run(
    tool,
    task_id: str,
    operation: str,
    reason: str = "",
    question: str | None = None,
    expectations: str | None = None,
    priority: Literal["critical", "high", "normal", "low"] | None = None,
):
    """Current lead only: start a backlog investigation; prioritize; accept a consumed reviewed submission; revise its question/expectations; defer an unstarted card; or cancel. Explain the decision. Priority uses create_task's named levels, highest first: critical, high, normal, low; omit to preserve the existing priority. Explicitly setting a named level replaces a historical numeric score without guessing its meaning. Acceptance means the scoped investigation is adequate, not that its theory is true. Revisions preserve prior definitions and invalidate stale consultations. Create linked new tasks for new questions; do not wait for an entire wave before advancing useful work."""
    return await tool.request(
        "board",
        task_id=task_id,
        operation=operation,
        reason=reason,
        question=question,
        expectations=expectations,
        priority=priority,
    )
