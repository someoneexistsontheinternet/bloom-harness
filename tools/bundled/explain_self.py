INTERACTIVE = True
NOTIFY_ON_SUCCESS = False


async def run(tool, explanation: str, wait: bool = False):
    """Explain your chosen tool actions before they execute. Write an open-ended public account of the considerations behind each tool choice and its specific arguments: relevant evidence and uncertainty, alternatives or tradeoffs that matter, why this scope/query/source/range/recipient is appropriate, and how the results will inform your work. Use as much detail as the decision needs; no fixed template or headings are required. Keep it grounded in available evidence, and distinguish intentions from observed results. Call this FIRST and include the ACTUAL action tool calls in the SAME response; do not stop after declaring what you intend to call or wait for this acknowledgement. If deliberately waiting without tools or a final message, set wait=true (or return an entirely empty response). It records your declared rationale with exact proposed calls, makes no model call, and needs no acknowledgement turn. Final-field text remains the outgoing message."""
    return await tool.request("explain_self", explanation=explanation, wait=wait)
