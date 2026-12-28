import asyncio
from bloom41.references import is_reference
from bloom41.messages import addressed

HANDLES_MESSAGE = True
NOTIFY_ON_SUCCESS = False
INTERACTIVE = True


async def run(
    tool, recipient: str, attachments: dict | None = None, approved_answer: str | None = None
):
    """Send your FINAL-field text to this recipient, optionally preparing attachments. One plain addressed message, including citations or saved review readings, needs no tool. To send the same final text to multiple recipients, include one send_message call per recipient in the same batch, including user when intended. Explicit sends take over routing; the final header does not add another delivery. Each recipient's preparation/delivery proceeds independently. Optional YAML review: [r123, {result_id: r456, section: passages}] expands saved evidence automatically. Explicit attachments may contain files (paths), references (compact previews/links), review (saved IDs or {result_id,section}), results (job IDs/result IDs), or tools ({name,args}). Include the ready body in the same response. Review forwarding uses no model call. Only selected unfinished preparation delays that recipient's delivery; if needed before writing, it persists for a later final without another send call. Progress/questions/conclusions share this path. Never put message prose in tool arguments. findings: PATH in the final header snapshots a working findings file. After explicit agreement, approved_answer=answerN publishes the earlier final-field draft verbatim; use recipient=user, no attachments and an empty final field."""
    if approved_answer is not None:
        if recipient != "user" or attachments:
            raise ValueError("An approved answer publishes its frozen text/evidence to user only")
        return await tool.request("publish_answer", draft=approved_answer)
    content = attachments or {}
    body = await tool.request("message_body")
    _, header = addressed(body["text"]) if body["text"].strip() else (None, {})
    if "review" in header:
        if not isinstance(header["review"], list) or not isinstance(
            content.get("review", []), list
        ):
            raise ValueError("The final-field review header must list saved readings")
        content = {**content, "review": [*content.get("review", []), *header["review"]]}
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
    finding = None
    if "findings" in header:
        if not isinstance(header["findings"], str):
            raise ValueError("findings names one saved text file or source reference")
        record = await tool.request("attach_file", path=header["findings"])
        finding = record["id"]
        attachments.extend([record["id"], *record.get("related", [])])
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
        "publish_message",
        recipient=recipient,
        attachments=list(dict.fromkeys(attachments)),
        findings_attachment=finding,
    )
