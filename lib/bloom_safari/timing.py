"""Small browser timing receipts, scoped to one page and free of source payloads."""

from contextlib import contextmanager
from contextvars import ContextVar
import time

CURRENT = ContextVar("bloom_browser_timing", default=None)


class Timings:
    def __init__(self):
        self.started = time.monotonic()
        self.phases = {}
        self.native = []

    def add(self, name, elapsed):
        value = self.phases.setdefault(name, {"calls": 0, "seconds": 0.0})
        value["calls"] += 1
        value["seconds"] += elapsed

    def result(self):
        return {
            "phases": {
                k: {"calls": v["calls"], "seconds": round(v["seconds"], 6)}
                for k, v in self.phases.items()
            },
            "native": self.native,
            "note": "Nested/overlapping intervals are not additive. Native execution ends at response-file write; queue includes dispatch.",
        }


@contextmanager
def recording(timings):
    token = CURRENT.set(timings)
    try:
        yield
    finally:
        CURRENT.reset(token)


@contextmanager
def phase(name):
    start = time.monotonic()
    try:
        yield
    finally:
        timing = CURRENT.get()
        if timing is not None:
            timing.add(name, time.monotonic() - start)


class MeasuredContext:
    def __init__(self, context):
        self.context = context

    async def __aenter__(self):
        with phase("open_or_acquire"):
            return await self.context.__aenter__()

    async def __aexit__(self, *args):
        with phase("close_or_release"):
            return await self.context.__aexit__(*args)


def native_call(action, started, *, ok, dispatch=None, queued=None, execution=None):
    timing = CURRENT.get()
    if timing is None:
        return
    timing.native.append(
        {
            "action": action,
            "offset_seconds": round(started - timing.started, 6),
            "seconds": round(time.monotonic() - started, 6),
            "ok": ok,
            "dispatch_seconds": round(dispatch, 6) if dispatch is not None else None,
            "queue_seconds": round(max(0, queued), 6) if queued is not None else None,
            "execution_seconds": round(max(0, execution), 6) if execution is not None else None,
        }
    )
