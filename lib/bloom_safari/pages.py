"""Bounded native windows, fair between searches rather than whole-batch leases."""

import asyncio
from contextlib import asynccontextmanager
import time

DEFAULT_WINDOWS = 6


class PageSkipped(RuntimeError):
    """A queued page ended before any native browser effect was accepted."""


class PageBudgetExpired(PageSkipped):
    pass


class PageCancelled(PageSkipped):
    pass


class PagePool:
    def __init__(self, limit=DEFAULT_WINDOWS, *, clock=time.monotonic):
        if type(limit) is not int or limit < 1:
            raise ValueError("Browser window limit must be a positive integer")
        self.limit = limit
        self.active = 0
        self.waiting = {}
        self.last_served = {}
        self.admissions = 0
        self.sequence = 0
        self.clock = clock

    def pump(self):
        while self.active < self.limit and self.waiting:
            pending = list(self.waiting.values())
            # Prefer direct URL reads, round-robin by operation within a class.
            # Every fourth admission serves the oldest page regardless of class.
            if self.admissions % 4 == 3:
                ticket = min(pending, key=lambda t: t["sequence"])
            else:
                ticket = min(
                    pending,
                    key=lambda t: (
                        not t["direct"],
                        self.last_served.get(t["operation"], -1),
                        t["sequence"],
                    ),
                )
            del self.waiting[ticket["page"]]
            if ticket["ready"].cancelled():
                continue
            required = ticket["required_seconds"]
            required = required() if callable(required) else required
            if ticket["deadline"] is not None and ticket["deadline"] - self.clock() < required:
                ticket["ready"].set_exception(
                    PageBudgetExpired(
                        f"Page not started: less than {required:.1f}s remains in its capture operation"
                    )
                )
                continue
            ticket["admitted"] = True
            self.active += 1
            self.admissions += 1
            self.last_served[ticket["operation"]] = self.admissions
            ticket["ready"].set_result(None)

    def promote(self, page):
        ticket = self.waiting.get(page)
        if ticket:
            ticket["direct"] = True
        return bool(ticket)

    def cancel_queued(self, page):
        ticket = self.waiting.pop(page, None)
        if ticket is None:
            return False
        if not ticket["ready"].done():
            ticket["ready"].set_exception(PageCancelled("Queued page cancelled by its owner"))
        return True

    def forget(self, operation):
        self.last_served.pop(operation, None)

    @asynccontextmanager
    async def slot(self, operation, page, *, direct=False, deadline=None, required_seconds=0):
        ticket = {
            "operation": operation,
            "page": page,
            "direct": direct,
            "sequence": self.sequence,
            "ready": asyncio.get_running_loop().create_future(),
            "admitted": False,
            "deadline": deadline,
            "required_seconds": required_seconds,
        }
        self.sequence += 1
        if page in self.waiting:
            raise ValueError("Duplicate page admission")
        self.waiting[page] = ticket
        self.pump()
        try:
            await ticket["ready"]
            yield
        finally:
            self.waiting.pop(page, None)
            if ticket["admitted"]:
                self.active -= 1
            self.pump()
