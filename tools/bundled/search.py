import asyncio
import hashlib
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
):
    """Search ordinary Safari for up to20 candidates, or read explicit urls with a question (query may be empty). Each captured source immediately starts its independent medium-effort reader with native images and coverage. One provisional useful source can reach your inbox before the final selection (up to7 sources,2 visual sources). Recent same-owner/fork captures are reused for5minutes with original capture times; refresh=True requests new navigation. Follow known source IDs/URLs and ask a specific missing question instead of duplicating another fork's broad search. Full originals and failures remain available."""
    if not (question.strip() or query.strip()):
        raise ValueError("Supply the actual reading question for URLs, or a discovery query")
    tasks, candidates, settled = {}, [], set()
    expected_sources = len(urls) if urls else None
    capture_finished = False
    sent_early = False
    usable = 0

    def selection(source, document, view):
        return {
            "id": source["id"],
            "url": source["url"],
            "title": document.get("title", ""),
            "source_id": view["source_id"],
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
        nonlocal sent_early, usable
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
                candidate.update(reader_status="capture_failed", error=source.get("error"))
                return None
            usable += 1
            projected = document["text"].encode()
            path = tool.path(source["text_path"])
            if projected != raw:
                path = tool.scratch / ("search-" + tool.job) / source["id"] / "document.txt"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(projected)
            view = await tool.invoke(
                "extract",
                {
                    "path": str(path),
                    "question": question or query,
                    "images": [i["path"] for i in source.get("images", [])],
                    "context": {
                        k: document[k]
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
                        )
                        if k in document
                    },
                },
            )
            candidate.update(
                reader_status="read",
                relevant=bool(view["relevant"] or view["visual_relevant"]),
                summary=view["summary"],
                source_id=view["source_id"],
            )
            settled.add(source["id"])
            more_evidence = bool(tasks.keys() - settled) or (
                not capture_finished and (expected_sources is None or len(tasks) < expected_sources)
            )
            if candidate["relevant"] and not sent_early and more_evidence:
                # One useful update, not one inference wake-up per page. Later
                # sources still participate in the final ranking and receipt.
                # A sole/final source only needs the normal completion message.
                sent_early = True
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
                            "query": query,
                            "summary": "First relevant source; search and final ranking are still in progress. "
                            + view["summary"],
                            "selected": [early],
                            "files": files,
                            "reference_files": references(source, view),
                        },
                        key="first-evidence",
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
        if event.get("kind") == "source":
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
    }
    if not usable:
        return {
            **result,
            "status": "capture_failed",
            "summary": "No usable source was captured. Originals and access failures are retained.",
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
    limitations.extend(
        "Early delivery unavailable for " + c["id"] + ": " + c["progress_error"]
        for c in candidates
        if c.get("progress_error")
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
    if len(result["selected"]) < 3:
        limitations.append(
            f"Only {len(result['selected'])} relevant distinct sources were available; no padding with irrelevant sources."
        )
    result.update(
        status="completed",
        limitations=limitations,
        summary="\n\n".join(
            f"{s['title']} ({s['url']}) — {s['source_id']}\n{s['evidence']['summary']}"
            for s in result["selected"]
        )
        or "No relevant evidence was found; see candidate decisions and limitations.",
    )
    result["reference_files"] = list(dict.fromkeys(result["reference_files"]))
    return result
