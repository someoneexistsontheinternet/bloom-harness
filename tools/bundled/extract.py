import asyncio
import hashlib
import json
import re

from bloom41.evidence import NumberedSource, READER_INSTRUCTION, SUMMARY_INSTRUCTION, SearchResult


def parsed(value):
    text = value["text"].strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", text, re.S)
    return json.loads(fenced.group(1) if fenced else text)


async def run(
    tool,
    path: str,
    question: str,
    start_char: int | None = None,
    end_char: int | None = None,
    images: list[str] | None = None,
    context: dict | None = None,
):
    """Explicitly read original source bytes for an actual question. Returns result_id for an immutable completed SearchResult, distinct from the original source_id. Pass result_id to peers or read_result to reuse its question, exact excerpts, omission summaries, images, coverage and provenance without inference. Use extract on the original source only for a genuine new reading gap. Optional bounds are 0-based half-open; independent32k-token windows run concurrently. Capture observation time is retained with the result, outside cached reader input. Originals and failures remain available; no hidden retries."""
    if not question.strip():
        raise ValueError("Supply the actual evidence question")
    source = tool.path(path)
    raw = source.read_bytes()
    if SearchResult.maybe(raw):
        raise ValueError(
            "This is a completed SearchResult. Use read_result(result_id) without inference; for a new question extract its original source_id."
        )
    checksum = hashlib.sha256(raw).hexdigest()
    published = await tool.request("attach_file", path=path, reference=True)
    source_id = published["source_id"]
    native = []
    for image in images or []:
        record = await tool.request("attach_file", path=image, reference=True)
        native.append(record["source_id"])
    reading_context = {k: v for k, v in (context or {}).items() if k != "captured_at"}

    async def finish(view, provenance, image_ids):
        result = SearchResult.create(
            question, view, context=context, provenance=provenance, images=image_ids
        )
        published = await tool.request(
            "attach_value", name="search-result.json", value=result.record()
        )
        # The broker may sanitize metadata; its frozen bytes define the returned ID.
        frozen = SearchResult(tool.path(published["source_id"]).read_bytes())
        return frozen.view()

    if tool.media(path).startswith("image/"):
        answer = await tool.model(
            "Inspect this native image for the actual question. Return JSON with summary and limitations. Distinguish visible facts from inference. "
            + SUMMARY_INSTRUCTION
            + "\n"
            + json.dumps(
                {
                    "question": question,
                    "source_id": tool.reference(source_id),
                    "context": reading_context,
                },
                sort_keys=True,
            ),
            sources=[source_id],
        )
        result = parsed(answer)
        return await finish(
            {
                "summary": result["summary"],
                "limitations": result.get("limitations", []),
                "source_id": source_id,
                "source_sha256": checksum,
                "calls": [answer["call_id"]],
                "image_path": source_id,
                "reference_files": [source_id],
            },
            [answer.get("provenance", {"call_id": answer["call_id"]})],
            [source_id],
        )
    text = raw.decode()
    left, right = start_char or 0, len(text) if end_char is None else end_char
    if not 0 <= left <= right <= len(text):
        raise ValueError("Requested source range is outside the file")
    document = NumberedSource.index(text)
    windows = []
    for window in document.windows(left, 32_000):
        if window.start >= right:
            break
        windows.append(document.window(window.start, min(window.end, right)))

    async def read(window, number):
        answer = await tool.model(
            [
                {"type": "input_text", "text": READER_INSTRUCTION},
                {
                    "type": "input_text",
                    "text": json.dumps(
                        {
                            "question": question,
                            "source_id": tool.reference(source_id),
                            "context": reading_context,
                            "range_start_char": window.start,
                            "range_end_char": window.end,
                            **window.metadata(),
                        },
                        sort_keys=True,
                    ),
                },
                {"type": "input_text", "text": window.render()},
            ],
            sources=native if number == 0 else [],
        )
        result = parsed(answer)
        if (
            type(result.get("relevant")) is not bool
            or not isinstance(result.get("summary"), str)
            or not isinstance(result.get("passages"), list)
            or not isinstance(result.get("summaries", []), list)
        ):
            raise ValueError("Reader returned an invalid source selection; original retained")
        view = window.view(result, source_id)
        if result["relevant"] and not view["passages"]:
            raise ValueError("Relevant source selection has no valid exact range")
        if not result["relevant"] and result["passages"]:
            raise ValueError("Irrelevant selection proposed quoted ranges")
        return (
            result,
            view,
            answer["call_id"],
            answer.get("provenance", {"call_id": answer["call_id"]}),
        )

    results = await asyncio.gather(
        *(read(w, n) for n, w in enumerate(windows)), return_exceptions=True
    )
    passages, sections, summaries, calls, coverage, limitations = [], [], [], [], [], []
    relevant, priority, visual, visual_reasons = False, 0, False, []
    provenance = []
    for window, value in zip(windows, results):
        bounds = {"start_char": window.start, "end_char": window.end, **window.metadata()}
        if isinstance(value, BaseException):
            limitation = type(value).__name__ + ": " + str(value)
            limitations.append(limitation)
            coverage.append({**bounds, "status": "unavailable", "error": limitation})
            sections.append({"kind": "unread", **bounds})
            continue
        result, view, call, reader = value
        offset = len(passages)
        passages.extend(view["passages"])
        sections.extend(
            {**s, **({"passage": s["passage"] + offset} if s["kind"] == "quote" else {})}
            for s in view["sections"]
        )
        summaries.append(result["summary"])
        calls.append(call)
        provenance.append(reader)
        relevant |= result["relevant"]
        score = result.get("priority", 2 if result["relevant"] else 0)
        priority = max(priority, score if type(score) is int and 0 <= score <= 3 else 0)
        visual |= bool(result.get("visual_relevant"))
        if result.get("visual_reason"):
            visual_reasons.append(str(result["visual_reason"]))
        limitations.extend(str(v) for v in result.get("limitations", []) if isinstance(v, str))
        coverage.append(
            {
                **bounds,
                "status": "read",
                **{k: view[k] for k in ("invalid_ranges", "invalid_summaries", "summary_complete")},
            }
        )
        if not view["summary_complete"]:
            limitations.append(
                "Some omitted ranges have no valid summary; see unavailable_summary sections."
            )
    if native and len(windows) > 1:
        limitations.append(
            "Native images were assessed alongside the first text window; later windows contain text only."
        )
    return await finish(
        {
            "summary": "\n".join(summaries),
            "relevant": relevant,
            "priority": priority,
            "passages": passages,
            "sections": sections,
            "coverage": coverage,
            "limitations": list(dict.fromkeys(limitations)),
            "source_id": source_id,
            "source_path": source_id,
            "source_sha256": checksum,
            "calls": calls,
            "visual_relevant": visual,
            "visual_reason": "\n".join(visual_reasons),
            "reference_files": [source_id, *native],
        },
        provenance,
        native,
    )
