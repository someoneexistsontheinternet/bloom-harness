from typing import Literal

INTERACTIVE = True


async def run(
    tool, action: Literal["list", "promote", "cancel"] = "list", pages: list[str] | None = None
):
    """Inspect your pending browser pages, promote needed queued page IDs, or cancel obsolete queued pages. IDs appear in search candidate updates or list. Running pages and captures joined by another request are preserved. Only pages owned by this execution identity can be changed."""
    return await tool.service("safari", control=action, pages=pages or [])
