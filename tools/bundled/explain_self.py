INTERACTIVE = True
NOTIFY_ON_SUCCESS = False


async def run(tool, explanation: str):
    """Explain your chosen tool actions before they execute. Write an open-ended public account of the considerations behind each tool choice and its specific arguments: relevant evidence and uncertainty, alternatives or tradeoffs that matter, why this scope/query/source/range/recipient is appropriate, and how the results will inform your work. Use as much detail as the decision needs; no fixed template or headings are required. Keep it grounded in available evidence, and distinguish intentions from observed results. Call this FIRST in the SAME response as the tools it explains. It records your declared rationale with the exact proposed calls, makes no model call, and does not wake you merely to acknowledge receipt. A note-only response may park. Final-field text remains the outgoing message."""
    return await tool.request("explain_self", explanation=explanation)
