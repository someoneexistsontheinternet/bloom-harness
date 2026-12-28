"""Scripted decisions exercise real tools and message delivery; no inference service."""

import json
import re


def message(text):
    return {
        "type": "message",
        "role": "assistant",
        "phase": "final_answer",
        "content": [{"type": "output_text", "text": text}],
    }


def invocation(name, arguments, ident):
    return {
        "type": "function_call",
        "name": name,
        "arguments": json.dumps(arguments),
        "call_id": ident,
    }


def evidence(request):
    for item in request["input"]:
        for part in item.get("content", []) if isinstance(item.get("content"), list) else []:
            if part.get("type") == "input_text":
                try:
                    yield json.loads(part["text"])
                except (ValueError, TypeError):
                    pass


class DemoProvider:
    simulated = True

    def __init__(self):
        self.requests = []

    async def generate(self, request):
        self.requests.append(request)
        raw = json.dumps(request["input"], ensure_ascii=False)
        model = request["model"]
        if model.endswith("terra"):
            # A terminal tool result or attachment can follow the actual request.
            # Find the latest explicit request in native user input, rather than
            # depending on which asynchronous result arrived last.
            ordinary = activity = timing = None
            for item in reversed(request["input"]):
                if item.get("role") != "user":
                    continue
                for part in reversed(item.get("content", [])):
                    text = part.get("text", "")
                    timing = re.search(r"Inbox timing review for ([\w-]+)", text)
                    ordinary = re.search(r"Gather only context useful to ([\w-]+)", text)
                    activity = re.search(r"Monitor the latest turn of ([\w-]+)", text)
                    if ordinary or activity or timing:
                        break
                if ordinary or activity or timing:
                    break
            if not (ordinary or activity or timing):
                raise ValueError(
                    "Scripted Terra requires an explicit context or monitoring request"
                )
            target = (timing or ordinary or activity).group(1)
            disposition = "deliver" if timing else "stage"
            output = [
                message(
                    f"---\ntarget: {target}\ndisposition: {disposition}\n---\nUse the supplied originals. Preserve the original request and check the real command output."
                )
            ]
        elif model.endswith("astra"):
            if "The checked result is 4" in raw:
                assert any(
                    isinstance(v, dict) and v.get("output", {}).get("stdout") == "4"
                    for v in evidence(request)
                ), "Astra must receive the real supporting result"
                output = [
                    message(
                        "---\ntarget: user\nexplain_self: The specialist supplied the real calculation output; I can now report the checked result.\n---\nThe checked result is 4. The specialist's real shell calculation and its output reached this review."
                    )
                ]
            else:
                output = [
                    invocation(
                        "create_agent",
                        {
                            "name": "calculator",
                            "responsibility": "Check arithmetic with executable evidence",
                        },
                        "create",
                    ),
                    message(
                        "---\ntarget: calculator\n---\nCalculate 2+2 with a real command and send me the result with its evidence."
                    ),
                ]
        else:
            outputs = [
                i
                for i in request["input"]
                if i.get("type") == "function_call_output"
                and i.get("call_id") == "explain-calculate"
            ]
            if not outputs:
                output = [invocation("bash", {"command": "printf '%s' \"$((2+2))\""}, "calculate")]
            else:
                assert any(
                    isinstance(v, dict) and v.get("stdout") == "4" for v in evidence(request)
                ), "Sol must see the actual result before reporting"
                handle = json.loads(outputs[0]["output"])["tools_calling"][0]["job"]
                output = [
                    invocation(
                        "send_message",
                        {"recipient": "astra", "attachments": {"results": [handle]}},
                        "send",
                    ),
                    message(
                        "---\ntarget: astra\nkind: report\n---\nThe checked result is 4. The command output is attached."
                    ),
                ]
        calls = [item for item in output if item.get("type") == "function_call"]
        if calls:
            output = [
                invocation(
                    "explain_self",
                    {
                        "explanation": "This scripted demonstration delegates arithmetic, computes it with the shell, "
                        "and forwards the actual command output so the recipient can check the result. "
                        "The chosen arguments belong to that bounded 2+2 demonstration: "
                        + ", ".join(c["name"] for c in calls),
                        "tools_calling": [
                            {"name": c["name"], "arguments": json.loads(c["arguments"])}
                            for c in calls
                        ],
                    },
                    "explain-" + calls[0]["call_id"],
                ),
                *[item for item in output if item.get("type") != "function_call"],
            ]
        return {"status": "completed", "model": model, "output": output}, []
