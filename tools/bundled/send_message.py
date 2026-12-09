import asyncio
from bloom41.references import is_reference

HANDLES_MESSAGE = True
NOTIFY_ON_SUCCESS = False
INTERACTIVE = True


async def run(tool, recipient: str, attachments: dict | None = None):
    """Attach selected content to your addressed FINAL-field message; include that body in this same response when ready. Plain messages/citations need no tool: just write the addressed final. Attachments may contain files (paths), references (compact previews/links), review (saved reading IDs, or {result_id, section: all|passages} for expanded evidence in the recipient's input), results (job IDs/result IDs), or tools ({name,args}). Review reuses existing readings without a model call. Select decisive evidence and qualifications, not every available source. Only selected unfinished preparation delays delivery. If its result is needed to compose your body, attachments persist for your later addressed final without another send call. Progress, questions and conclusions share this path. Never put message prose in tool arguments."""
    content = attachments or {}
    if set(content) - {"files", "references", "review", "results", "tools", "question"}:
        raise ValueError(
            "Attachments support files, references, review, results and tools (legacy question is ignored)"
        )
    for key in ("files", "references", "review", "results", "tools"):
        if not isinstance(content.get(key, []), list):
            raise ValueError(key + " must be a list")
    if not isinstance(content.get("question", ""), str):
        raise ValueError("The evidence question must be text")
    attachments = []
    # Freeze file revisions before awaiting other work.
    for path in content.get("files", []):
        if not isinstance(path, str):
            raise ValueError("File attachments must be paths")
        record = await tool.request("attach_file", path=path)
        attachments.extend([record["id"], *record.get("related", [])])
    for path in content.get("references", []):
        if not isinstance(path, str):
            raise ValueError("Reference attachments must be paths")
        record = await tool.request("attach_file", path=path, reference=True)
        attachments.extend([record["id"], *record.get("related", [])])
    for item in content.get("review", []):
        if isinstance(item, str):
            item = {"result_id": item, "section": "all"}
        if (
            not isinstance(item, dict)
            or set(item) - {"result_id", "section"}
            or not is_reference(item.get("result_id"))
            or item.get("section", "all") not in ("all", "passages")
        ):
            raise ValueError("Review entries need a saved result_id and section all or passages")
        record = await tool.request(
            "attach_file",
            path=item["result_id"],
            reference=True,
            reading_view=item.get("section", "all"),
        )
        attachments.extend([record["id"], *record.get("related", [])])

    async def existing(handle):
        if is_reference(handle):
            return await tool.request("attach_file", path=handle, reference=True)
        result = await tool.wait_result(handle)
        return await tool.request("attach_value", name=handle + ".json", value=result)

    async def prepare(spec, number):
        if (
            not isinstance(spec, dict)
            or set(spec) - {"name", "args"}
            or not isinstance(spec.get("name"), str)
            or not isinstance(spec.get("args", {}), dict)
        ):
            raise ValueError("Tool additions need name and args")
        if spec["name"] == "send_message":
            raise ValueError("Message preparation cannot recursively send another message")
        try:
            value = await tool.invoke(spec["name"], spec.get("args", {}))
        except Exception as exc:
            value = {"status": "unavailable", "tool": spec["name"], "error": str(exc)}
        return await tool.request(
            "attach_value", name=f"{number:03d}-{spec['name']}.json", value=value
        )

    additions = await asyncio.gather(
        *[existing(h) for h in content.get("results", [])],
        *[prepare(s, n) for n, s in enumerate(content.get("tools", []))],
    )
    for item in additions:
        attachments.extend([item["id"], *item.get("related", [])])
    return await tool.request(
        "publish_message", recipient=recipient, attachments=list(dict.fromkeys(attachments))
    )
