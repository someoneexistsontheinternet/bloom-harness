import json

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.models import ModelFailure
from test_models_context import Scripted, reply


async def test_recovery_only_turn_retains_inspected_origin_without_rebuying_failed_call(tmp_path):
    class InterruptedOnce(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            if len(self.requests) == 2:
                raise ModelFailure("Simulated interrupted purchase")
            return reply(""), []

    provider = InterruptedOnce()
    loop = Loop(tmp_path, provider)
    actor = Actor("astra")
    loop.models.grant(3)
    try:
        loop.messages.deliver("user", "astra", "Original objective", message_id="question")
        await loop.advance(actor, [loop.package("question")])
        assert loop.turns(actor)[0]["status"] == "completed"
        loop.messages.deliver(
            "tool:search",
            "astra",
            "Saved result",
            message_id="late-result",
            kind="tool_result",
            metadata={"origin": "question"},
        )
        await loop.advance(actor, [loop.package("late-result")])
        failed = loop.turns(actor)[1]
        assert failed["status"] == "blocked"
        loop.resume(actor, "Inspected the failed receipt; permit a new decision")
        recovery = next(p for p in loop.messages.pending(actor) if p["sender"] == "system")
        assert recovery["metadata"]["origin"] == "question"
        await loop.advance(actor, [recovery])
        resumed = loop.turns(actor)[-1]
        assert resumed["status"] == "completed"
        assert resumed["origin"] == "question"
        assert (
            loop.monitoring_context(actor, resumed)["origin_message"]["text"]
            == "Original objective"
        )
        assert len(provider.requests) == 3
        assert "Original objective" in json.dumps(provider.requests[-1]["input"])
        assert len(loop.store.events("model.failed")) == 1
        assert loop.turns(actor)[1]["status"] == "abandoned"
    finally:
        loop.store.close()
