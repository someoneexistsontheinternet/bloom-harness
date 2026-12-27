"""Real streaming, receipt recovery, controller dispatch and worker failure boundaries."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from email.utils import format_datetime
import json
import sys
import time

import httpx
import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.models import BudgetExceeded, ModelFailure, Models, Responses, final_text, retry_delay
from bloom41.reader_watch import ReaderLimits
from bloom41.store import Store
from test_delivery import done
from test_models_context import reply
from test_models_context import Scripted
from test_memory import approve
from bloom41.store import digest, encoded


def completed(text="A useful reading"):
    return {"type": "response.completed", "response": reply(text)}


class Stream(httpx.AsyncByteStream):
    def __init__(self, events=(), wait=None, tail=()):
        self.events, self.wait, self.tail = events, wait, tail
        self.closed = False

    async def __aiter__(self):
        for event in self.events:
            yield ("data: " + json.dumps(event) + "\n\n").encode()
        if self.wait:
            await self.wait.wait()
        for event in self.tail:
            yield ("data: " + json.dumps(event) + "\n\n").encode()

    async def aclose(self):
        self.closed = True


def provider_for(handler, kind="codex"):
    provider = Responses(kind, transport=httpx.MockTransport(handler))
    provider.headers = lambda: {}
    return provider


async def until(check):
    async with asyncio.timeout(3):
        while not check():
            await asyncio.sleep(0.005)


def quick_limits():
    return replace(
        ReaderLimits(), progress_seconds=0.01, review_after=0.08, max_seconds=0.25, total_seconds=3
    )


@pytest.mark.parametrize("kind", ["codex", "openai"])
async def test_repetition_stops_stream_then_one_changed_retry_preserves_images_and_receipts(
    tmp_path, kind
):
    requests, streams = [], []
    block = "This complete repeated fragment has enough distinctive text to expose a loop. "

    async def handle(request):
        assert not streams or streams[-1].closed
        requests.append(json.loads(request.content))
        stream = Stream(
            [{"type": "response.output_text.delta", "delta": block}] * 3000
            if len(requests) == 1
            else [completed()]
        )
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    store = Store(tmp_path)
    models = Models(store, provider_for(handle, kind))
    models.grant(2)
    original = {
        "model": "fixture",
        "instructions": "Select evidence",
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": "Keep material qualifications"},
                    {
                        "type": "input_image",
                        "image_url": "data:image/png;base64,Zml4dHVyZQ==",
                        "detail": "high",
                    },
                ],
            }
        ],
    }
    try:
        result = await models.call(
            Actor("astra"), original, call_id="read", purpose="tool_reader", profile="luna"
        )
        assert final_text(result) == "A useful reading"
        assert len(requests) == 2
        assert requests[0]["input"] == requests[1]["input"][:-1] == original["input"]
        assert requests[0]["instructions"] == requests[1]["instructions"]
        assert "reader_repetition" in requests[1]["input"][-1]["content"]
        assert (requests[0].get("max_output_tokens") == 8192) == (kind == "openai")
        failed = store.by_key("model-failed:read")["data"]
        assert failed["code"] == "reader_repetition" and failed["uncertain"]
        assert len(store.json(failed["trace"])) < 100
        assert models.completion("read")["data"]["id"] != "read"
        assert len(store.events("model.completed")) == len(store.events("model.retry")) == 1
        assert models.allowance() == 0
        store.sync(rebuild=True)
        reopened = Models(store, provider_for(handle, kind))
        assert (
            await reopened.call(
                Actor("astra"), original, call_id="read", purpose="tool_reader", profile="luna"
            )
            == result
        )
        assert len(requests) == 2
        with pytest.raises(ValueError):
            await reopened.call(
                Actor("astra"),
                {**original, "instructions": "Different"},
                call_id="read",
                purpose="tool_reader",
                profile="luna",
            )
    finally:
        store.close()


@pytest.mark.parametrize("limit", ["tokens", "characters", "trace"])
async def test_completed_json_is_bounded_too_but_owner_synthesis_has_separate_limits(
    tmp_path, limit
):
    requests = []

    async def handle(request):
        requests.append(json.loads(request.content))
        response = reply("Unique output " + " ".join(str(n) for n in range(120)))
        if limit == "tokens":
            response["usage"] = {"output_tokens": 9000}
        if limit == "trace":
            response["output"].append({"type": "reasoning", "encrypted_content": "x" * 5000})
        return httpx.Response(200, json=response)

    store = Store(tmp_path)
    models = Models(store, provider_for(handle))
    models.reader_limits = replace(
        ReaderLimits(),
        **(
            {"output_chars": 50}
            if limit == "characters"
            else {"trace_bytes": 1000}
            if limit == "trace"
            else {}
        ),
    )
    models.grant(3)
    try:
        with pytest.raises(ModelFailure):
            await models.call(
                Actor("astra"),
                {"input": []},
                call_id="bounded",
                purpose="tool_reader",
                profile="luna",
            )
        assert len(requests) == 2 and not store.events("model.completed")
        assert all(store.json(r["data"]["trace"]) for r in store.events("model.failed"))
        await models.call(Actor("astra"), {"input": []}, call_id="owner", profile="astra")
        assert models.completion("owner")
    finally:
        store.close()


@pytest.mark.parametrize("http", [True, False])
async def test_overload_hint_delays_one_new_purchase_and_success_survives_restart(tmp_path, http):
    times = []

    async def handle(request):
        times.append(time.monotonic())
        if len(times) == 1:
            error = {"code": "server_is_overloaded", "headers": {"retry-after-ms": "25"}}
            if http:
                return httpx.Response(429, headers={"retry-after": "0.025"}, json={"error": error})
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=Stream([{"type": "response.created"}, {"type": "error", "error": error}]),
            )
        return httpx.Response(200, json=reply("Recovered"))

    store = Store(tmp_path)
    models = Models(store, provider_for(handle))
    models.grant(2)
    try:
        result = await models.call(Actor("astra"), {"input": []}, call_id="owner", profile="astra")
        assert final_text(result) == "Recovered" and times[1] - times[0] >= 0.025
        assert not store.by_key("model-failed:owner")["data"]["uncertain"]
        assert models.completion("owner")["data"]["id"] != "owner"
        assert (
            await Models(store, provider_for(handle)).call(
                Actor("astra"), {"input": []}, call_id="owner", profile="astra"
            )
            == result
        )
        assert len(times) == 2
    finally:
        store.close()


def test_retry_hints_preserve_later_minimum_and_handle_dates_and_bad_values():
    assert retry_delay({"Retry-After": "3", "retry-after-ms": "4000"}) == 4
    assert retry_delay({"retry-after": "nan"}) is None
    assert retry_delay({"retry-after": "broken"}) is None
    future = datetime.fromtimestamp(time.time() + 20, timezone.utc)
    assert 18 < retry_delay({"Retry-After": format_datetime(future)}) <= 20


@pytest.mark.parametrize(
    "case", ["budget", "unknown", "controller", "long_hint", "repeated_overload"]
)
async def test_retries_are_bounded_and_never_hide_unknown_purchases(tmp_path, case):
    requests = []

    async def handle(request):
        requests.append(request)
        if case == "unknown":
            raise httpx.ReadError("Connection lost")
        return httpx.Response(
            429,
            headers={"retry-after": "601" if case == "long_hint" else "0"},
            json={"error": {"code": "rate_limit_exceeded"}},
        )

    store = Store(tmp_path)
    models = Models(store, provider_for(handle))
    models.grant(1 if case == "budget" else 4)
    try:
        with pytest.raises((BudgetExceeded, ModelFailure)):
            await models.call(
                Actor("astra"),
                {"input": []},
                call_id="once",
                profile="terra" if case == "controller" else "astra",
            )
        expected = 2 if case == "repeated_overload" else 1
        assert len(requests) == len(store.events("model.started")) == expected
        assert len(store.events("model.failed")) == expected
        with pytest.raises(ModelFailure):
            await models.call(Actor("astra"), {"input": []}, call_id="once")
        assert len(requests) == expected
    finally:
        store.close()


async def test_partial_stream_is_durable_before_completion_without_per_token_journal_writes(
    tmp_path,
):
    release = asyncio.Event()

    async def handle(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Stream(
                [{"type": "response.output_text.delta", "delta": "Evidence "}] * 20,
                release,
                [completed()],
            ),
        )

    store = Store(tmp_path)
    models = Models(store, provider_for(handle))
    models.reader_limits = quick_limits()
    models.grant(1)
    task = asyncio.create_task(
        models.call(
            Actor("astra"), {"input": []}, call_id="partial", purpose="tool_reader", profile="luna"
        )
    )
    try:
        await until(lambda: store.events("model.progress"))
        assert not store.events("model.completed")
        progress = store.events("model.progress")[0]["data"]
        assert store.read(progress["partial_text"]).decode() == "Evidence " * 20
        assert len(store.json(progress["trace_chunk"])) == 20
        assert len(store.events("model.progress")) == 1
        release.set()
        await task
        assert len(store.events("model.progress")) == 2
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        store.close()


@pytest.mark.parametrize(
    "decision",
    [
        "continue",
        "cancel",
        "retry",
        "invalid",
        "malformed",
        "foreign",
        "unavailable",
        "stale",
        "deadline",
    ],
)
async def test_slow_reader_uses_own_fork_terra_once_without_tools_or_peer_chatter(
    tmp_path, decision
):
    release, review_release = asyncio.Event(), asyncio.Event()
    requests, streams = [], []

    async def handle(request):
        body = json.loads(request.content)
        requests.append(body)
        if "terra" in body["model"]:
            assert body["tools"] == [] and not body["parallel_tool_calls"]
            assert "unusually slow stateless reader" in body["instructions"]
            if decision == "stale":
                await review_release.wait()
            disposition = "continue" if decision in ("stale", "deadline") else decision
            if decision == "malformed":
                return httpx.Response(200, json=reply("---\ntarget: [\n---\nInvalid YAML"))
            if decision == "foreign":
                return httpx.Response(
                    200, json=reply("---\ntarget: astra\ndisposition: continue\n---\nWrong owner")
                )
            return httpx.Response(
                200,
                json=reply(
                    f"---\ntarget: fork\ndisposition: {disposition}\n---\nThe result remains useful."
                ),
            )
        number = sum("luna" in r["model"] for r in requests)
        stream = Stream(
            [{"type": "response.output_text.delta", "delta": "Some incomplete output"}],
            release if number == 1 else None,
            [completed()],
        )
        streams.append(stream)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    loop = Loop(tmp_path, provider_for(handle))
    # Exercise controller ordering, not subsecond request construction/fsync speed.
    # In particular, the stale case must finish the read before releasing Terra.
    loop.models.reader_limits = replace(quick_limits(), max_seconds=3, total_seconds=5)
    loop.reader_reviews.timeout = 0.15 if decision == "unavailable" else 2
    actor = loop.agents.fork(Actor("astra"), "fork", {"input": []}, "Check a specific source")
    job = loop.jobs.submit(
        actor, "extract", {"path": "memory/L1.md", "question": "Preserve material conditions"}
    )
    loop.models.grant(3)
    read = asyncio.create_task(
        loop.model_api(actor, job, {"request": "Numbered source", "ordinal": 1})
    )
    advance = None
    try:
        await until(lambda: loop.store.events("reader.review_requested"))
        packet = loop.ready(loop.agents.terra(actor))
        assert len(packet) == 1 and packet[0]["metadata"]["reader_review"]
        if decision != "unavailable":
            advance = asyncio.create_task(loop.advance(loop.agents.terra(actor), packet))
            await until(lambda: any("terra" in r["model"] for r in requests))
            if decision == "stale":
                release.set()
                await read
                review_release.set()
            await advance
        if decision == "continue":
            release.set()
        if decision in ("continue", "retry", "stale"):
            assert (await read)["text"] == "A useful reading"
        else:
            with pytest.raises(ModelFailure):
                await read
        assert len(loop.store.events("reader.review_requested")) == 1
        assert len(loop.store.events("reader.review_ended")) == 1
        assert len(loop.store.events("message.prepared")) == 1
        assert not loop.messages.pending(loop.agents.terra(actor))
        assert all(s.closed for s in streams)
        if decision == "retry":
            assert len(streams) == 2 and len(loop.store.events("model.retry")) == 1
        if decision == "stale":
            assert loop.store.events("reader.review_decided")[0]["data"]["stale"]
        if decision == "deadline":
            assert loop.store.events("model.failed")[-1]["data"]["code"] == "reader_deadline"
    finally:
        release.set()
        review_release.set()
        await asyncio.gather(read, *([advance] if advance else []), return_exceptions=True)
        loop.store.close()


async def test_reader_deadline_returns_failure_to_nested_worker_before_executor_timeout(tmp_path):
    async def handle(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Stream(
                [{"type": "response.output_text.delta", "delta": "Incomplete"}], asyncio.Event()
            ),
        )

    loop = Loop(tmp_path, provider_for(handle), trusted_tools=sys.platform != "darwin")
    loop.models.reader_limits = replace(ReaderLimits(), max_seconds=0.05, progress_seconds=0.01)
    loop.models.grant(1)
    folder = loop.agents.path("astra") / "tools"
    (folder / "nested.py").write_text(
        'async def run(tool):\n    """Nested fixture."""\n    return await tool.invoke("child", {})\n'
    )
    (folder / "child.py").write_text(
        'async def run(tool):\n    """Read fixture."""\n    return await tool.model("Exact source question")\n'
    )
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(Actor("astra"), "nested", {})
        terminal = await done(loop.jobs, job["id"])
        assert terminal["status"] == "failed"
        assert all(j["status"] == "failed" for j in loop.jobs.states())
        assert len(loop.store.events("model.failed")) == 1
        assert loop.store.events("model.failed")[0]["data"]["code"] == "reader_deadline"
        assert not loop.jobs.pending_effects
        assert not loop.store.events("reader.review_requested")
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_cancellation_during_backoff_prevents_new_purchase(tmp_path):
    async def handle(request):
        return httpx.Response(
            429, headers={"retry-after": "0.1"}, json={"error": {"code": "server_is_overloaded"}}
        )

    loop = Loop(tmp_path, provider_for(handle))
    loop.models.grant(2)
    job = loop.jobs.submit(Actor("astra"), "extract", {"path": "memory/L1.md", "question": "q"})
    task = asyncio.create_task(
        loop.model_api(Actor("astra"), job, {"request": "Source", "ordinal": 1})
    )
    try:
        await until(lambda: loop.store.events("model.retry"))
        loop.jobs.state(job["id"], "cancelling", cancellation_reason="No longer needed")
        with pytest.raises(ModelFailure, match="cancelled"):
            await task
        assert (
            len(loop.store.events("model.started")) == len(loop.store.events("model.failed")) == 1
        )
    finally:
        await asyncio.gather(task, return_exceptions=True)
        loop.store.close()


async def test_completed_reader_reuse_outlives_its_original_executor_deadline(tmp_path):
    provider = Scripted(reply("Saved evidence"))
    loop = Loop(tmp_path, provider)
    loop.models.grant(1)
    first = loop.jobs.submit(Actor("astra"), "extract", {"path": "memory/L1.md", "question": "q"})
    args = {"request": "Same evidence", "ordinal": 1}
    try:
        original = await loop.model_api(Actor("astra"), first, args)
        loop.jobs.state(first["id"], "completed", launched_at="2000-01-01T00:00:00+00:00")
        second = loop.jobs.submit(Actor("astra"), "extract", first["arguments"])
        reused = await loop.model_api(Actor("astra"), second, args)
        assert reused["call_id"] == original["call_id"] and len(provider.requests) == 1
    finally:
        loop.store.close()


class OnceOverloaded(Scripted):
    def __init__(self, result=None):
        super().__init__(result)
        self.failed = False

    async def generate(self, request):
        if not self.failed:
            self.failed = True
            raise ModelFailure(
                "Explicit overload", uncertain=False, code="server_is_overloaded", retry_after=0
            )
        return await super().generate(request)


async def test_memory_approval_uses_the_actual_successful_retry(tmp_path):
    loop = Loop(tmp_path, OnceOverloaded(), trusted_tools=sys.platform != "darwin")
    loop.models.grant(2)
    actor = Actor("astra")
    args = {
        "path": "memory/L1.md",
        "text": "An exact owner decision",
        "expected_sha256": digest(b""),
    }
    await approve(loop, actor, "owner-approval", [args])
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            actor,
            "edit_file",
            args,
            turn="owner-approval",
            job_id="job_" + digest(encoded(["owner-approval", "0"]))[:24],
        )
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert (loop.agents.path(actor) / "memory/L1.md").read_text() == args["text"]
        assert loop.store.by_key("model-failed:owner-approval")
        assert loop.models.completion("owner-approval")["data"]["id"] != "owner-approval"
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_compaction_approval_and_recovery_resolve_successful_retry(tmp_path, monkeypatch):
    provider = OnceOverloaded(reply("Keep the exact user direction and evidence reference."))
    loop = Loop(tmp_path, provider)
    loop.models.grant(2)
    actor = Actor("astra")
    loop.context.append(
        actor, [{"role": "user", "content": "Recorded original input"}], key="original"
    )
    write = loop.store.event

    def interrupt(kind, *args, **kw):
        if kind == "context.snapshot" and args[1].get("approval"):
            raise RuntimeError("Exit before adoption")
        return write(kind, *args, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(loop.store, "event", interrupt)
        with pytest.raises(RuntimeError, match="before adoption"):
            await loop.context.compact(actor, loop.models, force=True)
    successful = loop.store.events("model.completed")[0]
    loop.store.close()
    reopened = Loop(tmp_path, provider)
    try:
        assert await reopened.context.compact(actor, reopened.models, force=True)
        assert reopened.context.snapshot(actor)["data"]["approval"] == successful["key"]
        assert len(reopened.store.events("model.started")) == 2
    finally:
        reopened.store.close()
