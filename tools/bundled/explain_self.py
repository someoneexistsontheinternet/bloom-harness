INTERACTIVE = True
NOTIFY_ON_SUCCESS = False


async def run(tool, explanation: str, tools_calling: list[dict], wait: bool = False):
    """Use this to note down what you observed, and explain why you decided to target the tool calls that you are going to do in sufficient detail so that when another agent analyzes this turn, it is able to quickly understand the full picture and the goal/role of the attempted tool calls. This helps enormously with clarity and allows others to quickly build on/continue/take over your work afterwards, without spending excessive amounts of time trying to guess what was the purpose of these tool calls. Supply tools_calling as objects with name and arguments, for example {"name":"read_file","arguments":{"path":"work/source.txt"}}. These entries execute now as independent jobs; their results arrive normally. Do not also emit those calls separately. Use a later turn for a call that needs another result. A note announcing a message does not send it: ready messages belong in your final field. Set wait=true when deliberately parking after this batch; later tool results or peer messages can still wake you. Without a final message or explicit wait, a finished batch whose results are all quiet or staged gets one continuation. To wait without actions, use tools_calling=[] and wait=true, or return an empty response."""
    return await tool.request(
        "explain_self", explanation=explanation, tools_calling=tools_calling, wait=wait
    )
