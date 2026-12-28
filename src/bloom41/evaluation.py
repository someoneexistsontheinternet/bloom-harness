"""Operator-only evaluation control; ordinary model execution has no request quota."""

import asyncio


class EvaluationPaused(RuntimeError):
    """The test stopped before a new purchase; never returned as an agent tool result."""


class Evaluation:
    def __init__(self, models, calls):
        if type(calls) is not int or calls < 1:
            raise ValueError("An evaluation needs a positive physical-request ceiling")
        self.store = models.store
        old = self.store.by_key("evaluation-configured")
        if old and old["data"]["calls"] != calls:
            raise ValueError("Resume with the recorded evaluation ceiling; it is not reset")
        self.plan = old or self.store.event(
            "evaluation.configured",
            "workspace",
            {"calls": calls, "baseline": len(self.store.events("model.started"))},
            key="evaluation-configured",
        )
        self.exhausted = asyncio.Event()
        self.attach(models)

    def attach(self, models):
        if models.store is not self.store:
            raise ValueError("An evaluation controller belongs to one workspace")
        if models.before_purchase is not None and models.before_purchase != self.admit:
            raise ValueError("This model client already has a purchase controller")
        models.before_purchase = self.admit

    def remaining(self):
        return self.plan["data"]["calls"] - (
            len(self.store.events("model.started")) - self.plan["data"]["baseline"]
        )

    async def admit(self, actor, request, *, call_id, purpose, profile, origin):
        # Returning from this coroutine does not yield: the caller immediately
        # records its purchase intent before another task can test the count.
        if self.remaining() > 0:
            return
        self.store.event(
            "evaluation.waiting",
            actor.scope,
            {
                "call": call_id,
                "purpose": purpose,
                "profile": profile,
                "origin": origin,
                "request": self.store.put_payload(request),
            },
            key="evaluation-waiting:" + call_id,
        )
        self.exhausted.set()
        # No exception enters a reader/tool response. The evaluation supervisor
        # settles accepted purchases and then stops the waiting execution.
        await asyncio.Future()

    def unsettled(self):
        return [
            row["data"]["id"]
            for row in self.store.events("model.started")
            if not self.store.by_key("model-completed:" + row["data"]["id"])
            and not self.store.by_key("model-failed:" + row["data"]["id"])
        ]

    async def run(self, awaitable):
        """Run test work, drain accepted purchases, and report a distinct paused result."""
        work = asyncio.ensure_future(awaitable)
        stopped = asyncio.create_task(self.exhausted.wait())
        try:
            done, _ = await asyncio.wait((work, stopped), return_when=asyncio.FIRST_COMPLETED)
            if work in done and not self.exhausted.is_set():
                return await work
            while self.unsettled():
                await asyncio.sleep(0.05)
            waiting = self.store.events("evaluation.waiting")
            self.store.event(
                "evaluation.paused",
                "workspace",
                {
                    "calls": self.plan["data"]["calls"],
                    "remaining": self.remaining(),
                    "waiting": [row["data"]["call"] for row in waiting],
                    "reason": "Evaluation stopped before an additional physical purchase",
                },
                key="evaluation-paused:" + str(waiting[-1]["seq"]),
            )
            raise EvaluationPaused("Evaluation paused; accepted purchases settled, work unfinished")
        finally:
            stopped.cancel()
            if not work.done():
                work.cancel()
            await asyncio.gather(stopped, work, return_exceptions=True)
