from typing import Literal

from bloom41.evidence import SearchResult

INTERACTIVE = True


async def run(
    tool,
    result_id: str,
    section: Literal["all", "passages", "sections", "coverage", "reader_provenance"] = "all",
    start: int = 0,
    limit: int = 20,
):
    """Retrieve an authorized completed SearchResult with ZERO model/browser calls. result_id names the saved reading; source_id inside it names original bytes. Returns the original question, exact excerpts, summaries, image IDs, coverage, limitations and provenance. Choose a section and0-based start/limit for longer results; use read_file on source_id for exact source ranges. Forward result_id via send_message references or cite it in your final field."""
    if type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a nonnegative start and limit from 1 to 100")
    result = SearchResult(tool.path(result_id).read_bytes())
    if section == "all":
        return result.view()
    if section not in ("passages", "sections", "coverage", "reader_provenance"):
        raise ValueError("Unknown SearchResult section")
    value = result.record()
    entries = value[section]
    end = min(len(entries), start + limit)
    return {
        "result_id": result.result_id,
        "question": value["question"],
        "source_id": value["source_id"],
        "section": section,
        "items": entries[start:end],
        "total_items": len(entries),
        "next_start": end if end < len(entries) else None,
        "reference_files": result.view()["reference_files"],
    }
