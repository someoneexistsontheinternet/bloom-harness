INTERACTIVE = True
NOTIFY_ON_SUCCESS = False


async def run(tool, explanation: str, tools_calling: list[str], wait: bool = False):
    """Leave an open-ended note about what you noticed and what led to your next actions. Put whatever helps the lead follow your work later without reading the full rollout; no required format or length. List the tool names you intend to call in tools_calling, then emit the actual native calls in the SAME response after this one. The list is a note, not an executable batch. No acknowledgement turn is needed. To deliberately wait, use tools_calling=[] and wait=true, or return an empty response. Final-field text remains your outgoing message."""
    return await tool.request(
        "explain_self", explanation=explanation, tools_calling=tools_calling, wait=wait
    )
