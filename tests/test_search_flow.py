from test_models_context import scripted_response
import asyncio
import json
from pathlib import Path
import sys
import time

import pytest

from bloom41.agents import Actor, PROFILES
from bloom41.loop import Loop
from bloom_safari.service import BrowserService
from test_delivery import done
from test_models_context import Scripted, reply
from test_loop import call
from test_search import PNG


class Pages:
    def __init__(self, workspace, operation):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def capture(self, url, destination, **geometry):
        destination.mkdir(parents=True, exist_ok=True)
        image = destination / "native.png"
        image.write_bytes(PNG)
        return {
            "url": url,
            "title": "Captured title",
            "status": "ok",
            "text": "Exact source evidence.\nA qualification.\n",
            "text_format": "document_markdown",
            "captured_at": "2026-11-29T00:00:00+00:00",
            "coverage": {"text": "Whole document"},
            "capture_coverage": [{"start_y": 0, "end_y": 512}],
            "more_below": True,
            "images": [{"path": str(image), "mime": "image/png", "width": 1, "height": 1}],
        }


def read_reply(request, *, summary="Exact evidence with its qualification."):
    content = request["input"][0]["content"]
    metadata = json.loads(content[1]["text"])
    assert "id" not in metadata["context"]
    assert metadata["context"]["capture_coverage"] == [{"start_y": 0, "end_y": 512}]
    assert metadata["context"]["more_below"] is True
    assert any(p["type"] == "input_image" for p in content)
    return reply(
        json.dumps(
            {
                "relevant": True,
                "priority": 3,
                "summary": summary,
                "passages": [{"start_line": 1, "end_line": metadata["last_line"]}],
                "summaries": [],
                "visual_relevant": True,
                "visual_reason": "Relevant column structure; limited viewport.",
                "limitations": [],
            }
        )
    ), []


async def until(loop, condition):
    async with asyncio.timeout(10):
        while not condition():
            await loop.jobs.pump()
            await asyncio.sleep(0.01)


async def test_capture_reader_and_owner_overlap_before_remaining_work_finishes(tmp_path):
    first_reader, second_capture, release_capture, second_reader, release_reader = [
        asyncio.Event() for _ in range(5)
    ]

    class Browser(Pages):
        async def capture(self, url, destination, **geometry):
            if url.endswith("/2"):
                await asyncio.wait_for(first_reader.wait(), 10)
                second_capture.set()
                await release_capture.wait()
            return await super().capture(url, destination, **geometry)

    class Provider(Scripted):
        owners = 0

        async def generate(self, request):
            self.requests.append(request)
            if request["model"].endswith("luna"):
                metadata = json.loads(request["input"][0]["content"][1]["text"])
                if metadata["context"]["url"].endswith("/1"):
                    first_reader.set()
                else:
                    second_reader.set()
                    await release_reader.wait()
                return read_reply(request)
            self.owners += 1
            if self.owners == 1:
                return scripted_response(
                    request,
                    {
                        "status": "completed",
                        "output": [
                            call(
                                "search",
                                {
                                    "query": "fixture",
                                    "urls": ["https://example.test/1", "https://example.test/2"],
                                },
                                "search",
                            )
                        ],
                    },
                ), []
            assert not release_capture.is_set()
            assert "Exact evidence with its qualification." in json.dumps(request["input"])
            assert "visual_relevant" in json.dumps(request["input"])
            assert any(
                isinstance(i.get("content"), list)
                and any(p.get("type") == "input_image" for p in i["content"])
                for i in request["input"]
            )
            assert any(
                p.get("type") == "function_call_output"
                and json.loads(p["output"])["status"] == "accepted"
                for p in request["input"]
            )
            return scripted_response(request, reply("")), []

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.services["safari"] = BrowserService(loop.store, Browser)
    loop.models.grant(4)
    loop.messages.deliver("user", "astra", "Read both sources", message_id="question")
    await loop.jobs.start()
    try:
        await loop.advance(Actor("astra"), loop.ready(Actor("astra")))
        search = next(j for j in loop.jobs.states() if j["name"] == "search")
        await until(loop, lambda: second_capture.is_set() and bool(loop.ready(Actor("astra"))))
        pending = loop.messages.pending("astra")
        assert len(pending) == 3 and all(p["metadata"]["partial"] for p in pending)
        assert sum(loop.needs_attention(p) for p in pending) == 1
        assert loop.jobs.get(search["id"])["status"] == "running"
        assert not loop.store.events("service.completed")
        await loop.advance(Actor("astra"), loop.ready(Actor("astra")))
        assert provider.owners == 2
        release_capture.set()
        await until(loop, second_reader.is_set)
        assert loop.jobs.get(search["id"])["status"] == "running"
        release_reader.set()
        terminal = await done(loop.jobs, search["id"])
        assert terminal["status"] == "completed", terminal
        progress = loop.store.events("job.progress")
        assert len(progress) == 4  # Candidates, two captures, one useful reading.
        assert sum(e["data"].get("notify", True) for e in progress) == 1
        await loop.notify_jobs()
        final = loop.messages.pending("astra")
        assert len(final) == 2
        assert len([p for p in final if not p["metadata"].get("partial")]) == 1
        assert len(loop.store.events("service.progress")) == 3
        assert len(loop.store.events("reader.sources")) == 2
    finally:
        release_capture.set()
        release_reader.set()
        await loop.jobs.close()
        loop.store.close()


async def test_same_owner_forks_share_inflight_snapshots_and_reads_with_refresh_and_expiry(
    tmp_path,
):
    entered, release = asyncio.Event(), asyncio.Event()
    captures, offset = [], [0]

    class Browser(Pages):
        async def capture(self, url, destination, **geometry):
            captures.append((url, geometry))
            entered.set()
            await release.wait()
            return await super().capture(url, destination, **geometry)

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            return read_reply(request)

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    service = BrowserService(loop.store, Browser, clock=lambda: time.time() + offset[0])
    loop.services["safari"] = service
    loop.models.grant(6)
    branch = loop.agents.fork(Actor("astra"), "child", {"input": []}, "Independent source question")
    args = {"query": "same", "question": "Exact same question", "urls": ["https://example.test/1"]}
    await loop.jobs.start()
    try:
        first = loop.jobs.submit(Actor("astra"), "search", args)
        await until(loop, entered.is_set)
        second = loop.jobs.submit(branch, "search", args)
        await until(loop, lambda: len(loop.store.events("service.started")) == 2)
        release.set()
        for job in (first, second):
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert len(captures) == len(provider.requests) == 1
        reused = loop.store.events("web.source_reused")
        assert len(reused) == 1 and reused[0]["data"]["from"]["mode"] == "in_flight"
        await loop.notify_jobs()
        for actor in (Actor("astra"), branch):
            package = next(
                p for p in loop.messages.pending(actor) if not p["metadata"].get("partial")
            )
            for item in package["attachments"]:
                assert loop.delivery.path(actor, item["source_id"]).read_bytes() == loop.store.read(
                    item["source"]
                )
        stamp = loop.store.events("web.snapshot")[0]["at"]
        # A new service instance reads durable snapshots; reuse does not refresh age.
        loop.services["safari"] = BrowserService(
            loop.store, Browser, clock=lambda: time.time() + offset[0]
        )
        for extra in ({}, {"refresh": True}, {"question": "Different question"}):
            job = loop.jobs.submit(Actor("astra"), "search", {**args, **extra})
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
            if not extra:
                assert len(captures) == 1 and loop.store.events("web.snapshot")[0]["at"] == stamp
        assert len(captures) == 2 and len(provider.requests) == 2
        offset[0] = 301
        job = loop.jobs.submit(Actor("astra"), "search", args)
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert len(captures) == 3
        offset[0] = 0
        loop.agents.create("other", "sol", "Separate owner", principal=Actor("astra"))
        job = loop.jobs.submit(Actor("other"), "search", args)
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert len(captures) == 4 and len(provider.requests) == 3
    finally:
        release.set()
        await loop.jobs.close()
        loop.store.close()


async def test_service_progress_replay_and_failed_effects_do_not_repeat_service(tmp_path):
    class Service:
        calls = 0

        async def stream(self, actor, job, args, emit):
            self.calls += 1
            await emit({"source": "one"})
            if args.get("fail"):
                raise RuntimeError("Accepted effect interrupted")
            return {"status": "completed"}

    service = Service()
    loop = Loop(tmp_path, Scripted(), services={"fixture": service})
    job = loop.jobs.submit(Actor("astra"), "search", {"query": "fixture"})
    events = []

    async def emit(value):
        events.append(value)

    args = {"name": "fixture", "ordinal": 1, "arguments": {}}
    for _ in range(2):
        assert await loop.service_api(Actor("astra"), job, args, emit=emit) == {
            "status": "completed"
        }
    assert service.calls == 1 and events == [{"source": "one"}] * 2
    assert len(loop.store.events("service.progress")) == 1
    args = {**args, "ordinal": 2, "arguments": {"fail": True}}
    with pytest.raises(RuntimeError, match="interrupted"):
        await loop.service_api(Actor("astra"), job, args, emit=emit)
    with pytest.raises(RuntimeError, match="unsettled"):
        await loop.service_api(Actor("astra"), job, args, emit=emit)
    assert service.calls == 2
    loop.store.close()


async def test_changed_source_images_question_or_effort_invalidate_reader_reuse(
    tmp_path, monkeypatch
):
    revisions = {"text": 0, "image": 0}

    class Browser(Pages):
        async def capture(self, url, destination, **geometry):
            page = await super().capture(url, destination, **geometry)
            page["text"] += "Revision " + str(revisions["text"]) + "\n"
            # Distinct retained image bytes; no decoding is performed by the scripted provider.
            Path(page["images"][0]["path"]).write_bytes(PNG + bytes([revisions["image"]]))
            return page

    class Provider(Scripted):
        async def generate(self, request):
            self.requests.append(request)
            return read_reply(request)

    provider = Provider()
    loop = Loop(tmp_path, provider, trusted_tools=sys.platform != "darwin")
    loop.services["safari"] = BrowserService(loop.store, Browser)
    loop.models.grant(5)
    args = {
        "query": "",
        "question": "Original question",
        "urls": ["https://example.test/1"],
        "refresh": True,
    }
    await loop.jobs.start()
    try:
        for change, expected in (
            ("initial", 1),
            ("same", 1),
            ("text", 2),
            ("image", 3),
            ("question", 4),
            ("effort", 5),
        ):
            if change in revisions:
                revisions[change] += 1
            elif change == "question":
                args["question"] = "A genuinely different question"
            elif change == "effort":
                monkeypatch.setitem(PROFILES["luna"], "effort", "high")
            job = loop.jobs.submit(Actor("astra"), "search", dict(args))
            assert (await done(loop.jobs, job["id"]))["status"] == "completed"
            assert len(provider.requests) == expected
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_early_delivery_failure_does_not_discard_final_evidence(tmp_path):
    release_reader = asyncio.Event()

    class Provider(Scripted):
        async def generate(self, request):
            metadata = json.loads(request["input"][0]["content"][1]["text"])
            if metadata["context"]["url"].endswith("/2"):
                await release_reader.wait()
            return read_reply(request)

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    loop.models.grant(2)
    loop.services["safari"] = BrowserService(loop.store, Pages)

    async def unavailable(actor, job, args):
        release_reader.set()
        raise RuntimeError("Progress publication interrupted")

    loop.jobs.handlers["publish_result"] = unavailable
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(
            Actor("astra"),
            "search",
            {"query": "fixture", "urls": ["https://example.test/1", "https://example.test/2"]},
        )
        state = await done(loop.jobs, job["id"])
        result = loop.store.json(state["result"])
        assert state["status"] == "completed" and len(result["selected"]) == 1
        assert result["candidates"][0]["reader_status"] == "read"
        assert any("Early delivery unavailable" in text for text in result["limitations"])
    finally:
        release_reader.set()
        await loop.jobs.close()
        loop.store.close()


@pytest.mark.parametrize(
    "urls",
    [None, ["https://example.test/1"], ["https://example.test/1", "https://example.test/1#copy"]],
)
async def test_single_source_stages_capture_but_only_final_result_wakes(tmp_path, urls):
    class Provider(Scripted):
        async def generate(self, request):
            return read_reply(request)

    class Service(BrowserService):
        async def discover(self, browser, query, operation, *, max_sources=5):
            return [{"id": "one", "rank": 1, "url": "https://example.test/1"}], []

    loop = Loop(tmp_path, Provider(), trusted_tools=sys.platform != "darwin")
    loop.models.grant(1)
    loop.services["safari"] = Service(loop.store, Pages)
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(Actor("astra"), "search", {"query": "fixture", "urls": urls})
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        (progress,) = loop.store.events("job.progress")
        assert progress["data"]["notify"] is False
        assert len(loop.messages.pending("astra")) == 1 and not loop.ready(Actor("astra"))
        await loop.notify_jobs()
        packages = loop.messages.pending("astra")
        assert len(packages) == 2 and sum(loop.needs_attention(p) for p in packages) == 1
        assert len(loop.ready(Actor("astra"))) == 2
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_progress_recovery_freezes_files_and_nested_preparation_does_not_wake(
    tmp_path, monkeypatch
):
    loop = Loop(tmp_path, Scripted())
    source = loop.agents.path("astra") / "work/evidence.txt"
    source.write_text("Accepted revision")
    job = loop.jobs.submit(Actor("astra"), "search", {"query": "fixture"})
    deliver = loop.delivery.messages.deliver

    def interrupted(*args, **kwargs):
        raise RuntimeError("Interrupted before inbox publication")

    monkeypatch.setattr(loop.delivery.messages, "deliver", interrupted)
    with pytest.raises(RuntimeError, match="Interrupted"):
        await loop.delivery.publish_result(
            Actor("astra"),
            job,
            {"key": "first", "value": {"files": [str(source)], "summary": "Evidence"}},
        )
    source.write_text("Later edited bytes")
    monkeypatch.setattr(loop.delivery.messages, "deliver", deliver)
    await loop.delivery.recover_progress()
    await loop.delivery.recover_progress()
    packages = loop.messages.pending("astra")
    assert len(packages) == 1 and packages[0]["metadata"]["partial"]
    assert any(
        loop.store.read(a["source"]) == b"Accepted revision" for a in packages[0]["attachments"]
    )
    assert not any(
        loop.store.read(a["source"]) == b"Later edited bytes" for a in packages[0]["attachments"]
    )
    child = loop.jobs.submit(
        Actor("astra"), "search", {"query": "fixture"}, parent=job["id"], wake=False
    )
    result = await loop.delivery.publish_result(
        Actor("astra"), child, {"key": "first", "value": {"summary": "Nested evidence"}}
    )
    assert not result["woke"] and len(loop.messages.pending("astra")) == 1
    loop.store.close()


async def test_cancelled_stream_consumer_keeps_service_receipts_until_settlement(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    class Service:
        async def stream(self, actor, job, args, emit):
            await emit({"ready": True})
            entered.set()
            await release.wait()
            await emit({"finished": True})
            return {"status": "completed"}

    loop = Loop(
        tmp_path,
        Scripted(),
        services={"fixture": Service()},
        trusted_tools=sys.platform != "darwin",
    )
    folder = loop.agents.path("astra")
    (folder / "tools/streamer.py").write_text('''async def run(tool):
    """Consume one event and wait for the accepted service."""
    async def event(value):
        tool.path("scratch/event.txt", write=True).write_text(str(value))
    return await tool.service("fixture", on_event=event)
''')
    await loop.jobs.start()
    try:
        job = loop.jobs.submit(Actor("astra"), "streamer", {})
        await until(loop, lambda: entered.is_set() and (folder / "scratch/event.txt").exists())
        assert (await loop.jobs.cancel(job["id"]))["status"] == "uncertain"
        release.set()
        await until(loop, lambda: not loop.jobs.pending_effects)
        assert loop.jobs.get(job["id"])["status"] == "cancelled"
        assert len(loop.store.events("service.completed")) == 1
        assert len(loop.store.events("service.progress")) == 2
    finally:
        release.set()
        await loop.jobs.close()
        loop.store.close()
