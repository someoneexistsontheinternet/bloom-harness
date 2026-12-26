import hashlib
import os
from pathlib import Path
import uuid

INTERACTIVE = True


async def run(
    tool,
    path: str,
    text: str | None = None,
    expected_sha256: str | None = None,
    replacements: list[dict] | None = None,
    notify: bool = True,
    review_id: str | None = None,
    task_status: str | None = None,
    task_summary: str | None = None,
    aliases: list[str] | None = None,
):
    """Create/replace a whole text file, or apply small exact replacements [{old,new}] atomically. Each old string must occur exactly once. Whole-file replacement requires its observed SHA-256; replacements may also supply one. Use replacements for plan updates. Set notify=false to stage a successful bookkeeping result without its own wake; failures still wake you. Use explain_self.wait=true when deliberately parking after a quiet batch. Memory edits use the same full-text/patch interface with owner approval and revision checks. For a reviewed L1 task change, supply review_id from review_task and the proposed task_status; completion/cancellation/supersession requires that review. task_summary is an optional short catalog description; aliases apply to entity notes."""
    if type(notify) is not bool or (text is None) == (replacements is None):
        raise ValueError("Supply either text or replacements, and a boolean notify")
    if Path(path).parts and Path(path).parts[0] in ("memory", "shared"):
        extra = {
            key: value
            for key, value in {
                "replacements": replacements,
                "review_id": review_id,
                "task_status": task_status,
                "task_summary": task_summary,
                "aliases": aliases,
            }.items()
            if value is not None
        }
        result = await tool.request(
            "memory_write", path=path, text=text, expected_sha256=expected_sha256, **extra
        )
        return {**result, **({"attention": False} if not notify else {})}
    if any(value is not None for value in (review_id, task_status, task_summary, aliases)):
        raise ValueError("Memory review/task fields require a memory path")
    target = tool.path(path, write=True)
    original = target.read_bytes() if target.exists() else None
    current = hashlib.sha256(original).hexdigest() if original is not None else None
    if (replacements is None or expected_sha256 is not None) and current != expected_sha256:
        raise ValueError("File revision changed; read the current file before editing")
    if replacements is not None:
        if not replacements or original is None:
            raise ValueError("Replacements require an existing file and at least one edit")
        text = original.decode()
        for change in replacements:
            if (
                not isinstance(change, dict)
                or set(change) != {"old", "new"}
                or not isinstance(change["old"], str)
                or not change["old"]
                or not isinstance(change["new"], str)
            ):
                raise ValueError("Each replacement needs nonempty old text and new text")
            if text.count(change["old"]) != 1:
                raise ValueError("Old text must occur exactly once; read the current file")
            text = text.replace(change["old"], change["new"], 1)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name("." + target.name + "." + uuid.uuid4().hex)
    try:
        with temporary.open("xb") as output:
            output.write(text.encode())
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "path": str(target),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "bytes": len(text.encode()),
        **({"attention": False} if not notify else {}),
    }
