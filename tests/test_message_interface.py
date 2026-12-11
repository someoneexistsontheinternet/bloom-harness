import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.tool import definition
from test_delivery import done, turn
from test_models_context import Scripted


async def test_optional_attachments_keep_body_in_final_and_alias_reuses_job(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    schema = definition(loop.agents.path(actor) / "tools/send_message.py")["schema"]
    assert schema["parameters"]["required"] == ["recipient"]
    assert "attachments" in schema["parameters"]["properties"]
    assert "additional_content" not in schema["parameters"]["properties"]
    body = "---\ntarget: user\n---\nAn ordinary question, unchanged.\n"
    turn(loop.store, actor, "t", body)
    loop.save_turn(loop.turn("t"), input_ids=[], status="completed", agent="astra", branch=None)
    job = loop.jobs.submit(
        actor,
        "send_message",
        {"recipient": "user", "additional_content": {}},
        job_id="send",
        turn="t",
    )
    assert job["arguments"] == {"recipient": "user", "attachments": {}}
    assert loop.jobs.submit(actor, "send_message", job["arguments"], job_id="send", turn="t") == job
    await loop.jobs.start()
    try:
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert loop.store.read(loop.messages.pending("user")[0]["body"]).decode() == body
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


async def test_old_nested_caller_runs_new_send_tool_with_normalized_arguments(tmp_path):
    loop = Loop(tmp_path, Scripted(), trusted_tools=sys.platform != "darwin")
    actor = Actor("astra")
    (loop.agents.path(actor) / "tools/old_caller.py").write_text(
        'async def run(tool):\n    return await tool.invoke("send_message", {"recipient": "user", "additional_content": {}})\n'
    )
    turn(loop.store, actor, "t", "Final-field message from a frozen older caller.")
    loop.save_turn(loop.turn("t"), input_ids=[], status="completed", agent="astra", branch=None)
    job = loop.jobs.submit(actor, "old_caller", {}, turn="t")
    await loop.jobs.start()
    try:
        assert (await done(loop.jobs, job["id"]))["status"] == "completed"
        assert len(loop.messages.pending("user")) == 1
        assert not loop.models.provider.requests
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_ambiguous_attachment_names_and_tool_argument_body_are_rejected(tmp_path):
    import jsonschema

    loop = Loop(tmp_path, Scripted())
    try:
        with pytest.raises(ValueError, match="both names"):
            loop.jobs.submit(
                Actor("astra"),
                "send_message",
                {"recipient": "user", "attachments": {}, "additional_content": {}},
            )
        with pytest.raises(jsonschema.ValidationError):
            loop.jobs.submit(
                Actor("astra"), "send_message", {"recipient": "user", "body": "Wrong place"}
            )
    finally:
        loop.store.close()
