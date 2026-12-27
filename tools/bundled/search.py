import asyncio
import hashlib
import json
from typing import Literal

from bloom_safari.web_document import page_document


async def run(
    tool,
    query: str = "",
    question: str = "",
    urls: list[str] | None = None,
    start: int = 0,
    width: Literal[512, 1024] = 512,
    height: Literal[512, 1024, 2048, 4096] = 2048,
    refresh: bool = False,
    max_sources: int = 5,
):
    """Search ordinary Safari, or read explicit urls with a question (query may be empty). max_sources is a ceiling of 1–20, default 5; explicit URL lists are processed as supplied. Completed readings arrive incrementally as result_id values; reuse them with read_result. Same-owner/fork captures cache for 5 minutes; refresh=True requests new navigation. Use known URLs for targeted gaps."""
    if not (question.strip() or query.strip()):
        raise ValueError("Supply the actual reading question for URLs, or a discovery query")
    tasks, candidates, settled = {}, [], set()
    expected_sources = len(urls) if urls else None
    capture_finished = False
    published_evidence = set()
    progress_errors = []
    usable = 0

    def selection(source, document, view):
        return {
            "id": source["id"],
            "url": source["url"],
            "title": document.get("title", ""),
            "source_id": view["source_id"],
            "result_id": view["result_id"],
            "evidence": view,
            "captured_at": source.get("captured_at"),
            "reused_from": source.get("reused_from"),
        }

    def references(source, view):
        return [source["text_path"], source["metadata_path"], *view["reference_files"]]

    def visuals(source):
        return [
            {
                **{
                    k: image[k]
                    for k in ("mime", "width", "height", "start_y", "end_y", "sha256")
                    if k in image
                },
                "source_id": "source:" + image["sha256"],
            }
            for image in source.get("images", [])
        ]

    async def read(source):
        nonlocal usable
        candidate = {k: source[k] for k in ("id", "rank", "url", "status") if k in source}
        candidates.append(candidate)
        try:
            raw = tool.path(source["text_path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != source["text_hash"]:
                raise ValueError("Captured text changed before reading")
            for native in source.get("images", []):
                if (
                    hashlib.sha256(tool.path(native["path"]).read_bytes()).hexdigest()
                    != native["sha256"]
                ):
                    raise ValueError("Captured native image changed before reading")
            document = page_document({**source, "text": raw.decode()})
            if source["status"] not in ("ok", "partial"):
                candidate.update(reader_status=source["status"], error=source.get("error"))
                return None
            usable += 1
            projected = document["text"].encode()
            path = tool.path(source["text_path"])
            if projected != raw:
                path = tool.scratch / ("search-" + tool.job) / source["id"] / "document.txt"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(projected)
            # Publish references before commissioning a reader. Availability is
            # not a relevance judgment and does not buy a separate owner turn.
            try:
                await tool.publish(
                    {
                        "status": "captured",
                        "reader_status": "unread",
                        "provisional": True,
                        "query": query,
                        "question": question or query,
                        "summary": "Captured source available; relevance is not yet assessed. Reading continues. "
                        + document.get("title", source["url"]),
                        "available": [
                            {
                                "id": source["id"],
                                "url": source["url"],
                                "title": document.get("title", ""),
                                "source_id": "source:" + hashlib.sha256(projected).hexdigest(),
                                "capture_status": source["status"],
                                "captured_at": source.get("captured_at"),
                                "reused_from": source.get("reused_from"),
                                "images": visuals(source),
                            }
                        ],
                        "reference_files": [
                            str(path),
                            source["metadata_path"],
                            *[i["path"] for i in source.get("images", [])],
                        ],
                    },
                    key="capture-" + source["id"],
                    notify=False,
                )
            except Exception as exc:
                candidate["capture_progress_error"] = type(exc).__name__ + ": " + str(exc)
            view = await tool.invoke(
                "extract",
                {
                    "path": str(path),
                    "question": question or query,
                    "images": [i["path"] for i in source.get("images", [])],
                    "context": {
                        k: source.get("captured_at") if k == "captured_at" else document[k]
                        for k in (
                            "url",
                            "title",
                            "author",
                            "published",
                            "status",
                            "coverage",
                            "capture_coverage",
                            "more_below",
                            "error",
                            "notice",
                            "text_format",
                            "captured_at",
                        )
                        if k in document or k == "captured_at"
                    },
                },
            )
            candidate.update(
                reader_status="read",
                relevant=bool(view["relevant"] or view["visual_relevant"]),
                summary=view["summary"],
                source_id=view["source_id"],
                result_id=view["result_id"],
            )
            settled.add(source["id"])
            more_evidence = bool(tasks.keys() - settled) or (
                not capture_finished and (expected_sources is None or len(tasks) < expected_sources)
            )
            fingerprint = hashlib.sha256(
                json.dumps(
                    {
                        "source": view["source_id"],
                        "summary": view["summary"],
                        "passages": view["passages"],
                        "images": [i["sha256"] for i in source.get("images", [])]
                        if view["visual_relevant"]
                        else [],
                        "visual_reason": view.get("visual_reason"),
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            if candidate["relevant"] and fingerprint not in published_evidence and more_evidence:
                # Every distinct useful result may unblock the owner. Arrivals
                # during a turn accumulate in its inbox for the next turn. A
                # sole/final source already has immediate terminal delivery.
                published_evidence.add(fingerprint)
                early = selection(source, document, view)
                files = []
                if view["visual_relevant"]:
                    early["images"] = visuals(source)
                    files = [image["source_id"] for image in early["images"]]
                try:
                    await tool.publish(
                        {
                            "status": "partial",
                            "provisional": True,
                            "reader_status": "read",
                            "query": query,
                            "question": question or query,
                            "summary": "Additional relevant evidence; search and final ranking are still in progress. "
                            + view["summary"],
                            "selected": [early],
                            "files": files,
                            "reference_files": references(source, view),
                        },
                        key="evidence-" + fingerprint,
                    )
                except Exception as exc:
                    # A progress-delivery fault must not discard valid evidence
                    # from the final result. Durable intent handles recovery.
                    candidate["progress_error"] = type(exc).__name__ + ": " + str(exc)
            return source, document, view
        except Exception as exc:
            candidate.update(
                reader_status="unavailable", error=type(exc).__name__ + ": " + str(exc)
            )
            return None
        finally:
            settled.add(source["id"])

    async def captured(event):
        nonlocal expected_sources
        if event.get("kind") == "candidates":
            expected_sources = event["source_count"]
            if expected_sources <= 1:
                return  # A single target needs no separate candidate-selection packet.
            try:
                await tool.publish(
                    {
                        "status": "queued",
                        "reader_status": "unread",
                        "query": query,
                        "summary": "Discovered candidates, not evidence yet. browser_pages can inspect, promote or cancel your queued page IDs.",
                        "candidates": event["candidates"],
                    },
                    key="candidates-" + event["operation"],
                    notify=False,
                )
            except Exception as exc:
                progress_errors.append(type(exc).__name__ + ": " + str(exc))
        elif event.get("kind") == "source":
            expected_sources = event.get("source_count", expected_sources)
            source = event["source"]
            if source["id"] not in tasks:
                tasks[source["id"]] = asyncio.create_task(read(source))

    try:
        capture = await tool.service(
            "safari",
            on_event=captured,
            query=query,
            urls=urls,
            start=start,
            width=width,
            height=height,
            refresh=refresh,
            max_sources=max_sources,
        )
        # Services without streaming support and completed legacy receipts still work.
        for source in capture.pop("sources"):
            await captured({"kind": "source", "source": source})
        capture_finished = True
        reviewed = await asyncio.gather(*tasks.values())
    finally:
        for task in tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
    result = {
        **capture,
        "selected": [],
        "candidates": sorted(candidates, key=lambda c: c.get("rank", 0)),
        "files": [],
        "reference_files": [],
        **({"progress_errors": progress_errors} if progress_errors else {}),
    }
    if not usable:
        status = capture.get("status")
        return {
            **result,
            "status": status if status in ("no_results", "discovery_failed") else "capture_failed",
            "summary": "The search page explicitly reported no matching results."
            if status == "no_results"
            else "Search discovery could not extract usable candidates; see discovery_limitation."
            if status == "discovery_failed"
            else "No usable source was captured. Originals and access failures are retained.",
            "error": capture.get("error"),
        }
    choices = [
        item for item in reviewed if item and (item[2]["relevant"] or item[2]["visual_relevant"])
    ]
    choices.sort(key=lambda item: (-item[2]["priority"], item[0].get("rank", 0)))
    limitations = [
        "Reader unavailable for " + c["id"]
        for c in candidates
        if c.get("reader_status") == "unavailable"
    ]
    limitations.extend("Candidate notice unavailable: " + e for e in progress_errors)
    if capture.get("discovery_limitation"):
        limitations.append(capture["discovery_limitation"])
    limitations.extend(
        "Early delivery unavailable for " + c["id"] + ": " + c["progress_error"]
        for c in candidates
        if c.get("progress_error")
    )
    limitations.extend(
        "Capture notice unavailable for " + c["id"] + ": " + c["capture_progress_error"]
        for c in candidates
        if c.get("capture_progress_error")
    )
    seen, visual_count = set(), 0
    for source, document, view in choices:
        if view["source_id"] in seen or len(result["selected"]) >= 7:
            continue
        seen.add(view["source_id"])
        selected = selection(source, document, view)
        result["reference_files"].extend(references(source, view))
        if view["visual_relevant"] and visual_count < 2:
            visual_count += 1
            selected["images"] = visuals(source)
            result["files"].extend(i["source_id"] for i in selected["images"])
        result["selected"].append(selected)
    result.update(
        status="completed",
        limitations=limitations,
        summary="\n\n".join(
            f"{s['title']} ({s['url']}) — completed reading {s['result_id']}\n{s['evidence']['summary']}"
            for s in result["selected"]
        )
        or "No relevant evidence was found; see candidate decisions and limitations.",
    )
    result["reference_files"] = list(dict.fromkeys(result["reference_files"]))
    return result
