import asyncio
from bloom41.references import is_reference

HANDLES_MESSAGE = True
NOTIFY_ON_SUCCESS = False
INTERACTIVE = True


async def run(tool, recipient: str, attachments: dict | None = None):
    """Send any addressed message using its exact FINAL-field text as the body. Optional attachments select files (paths), references (paths or saved result_ids), results (job IDs or result_ids), or tools ({name,args}) that prepare evidence. Progress, questions, blockers, corrections and conclusions use this same path; no message category is required. Plain addressed final text and source citations are delivered automatically, so no preparation call or acknowledgement turn is needed for them. Select only evidence useful to this message; full saved readings stay retrievable. Existing result_ids transfer without inference. Only selected unfinished dependencies hold this message; new extraction requires an explicit tool request. Prepared attachments survive until the next addressed final response. The harness adds incremental activity separately; never put the message body in tool arguments."""
    content = attachments or {}
    if set(content) - {"files", "references", "results", "tools", "question"}:
        raise ValueError(
            "Attachments support files, references, results and tools (legacy question is ignored)"
        )
    for key in ("files", "references", "results", "tools"):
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
