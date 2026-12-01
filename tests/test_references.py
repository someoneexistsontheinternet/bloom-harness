from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pytest

from bloom41.agents import Actor, Agents
from bloom41.context import Context
from bloom41.delivery import Delivery
from bloom41.evidence import SearchResult
from bloom41.jobs import Jobs
from bloom41.messages import Messages
from bloom41.references import citation_view, project
from bloom41.store import Store
from bloom41.tool import resolve_path


def reading(store):
    source = store.put("Original qualification.", "text/plain")
    ident = "source:" + source["sha256"]
    value = SearchResult.create(
        "Actual question",
        {
            "source_id": ident,
            "summary": "A scoped conclusion",
            "reference_files": [ident],
            "passages": [{"text": "Original qualification.", "source": ident}],
        },
        context={"url": "https://example.com/document", "title": "Original source"},
    )
    return source, value, store.put(value.record())


def test_names_survive_concurrent_registration_and_reindex(tmp_path):
    store = Store(tmp_path)
    ref = store.put("same object", "text/plain")
    store.close()

    def register(_):
        other = Store(tmp_path)
        try:
            return other.reference(ref)
        finally:
            other.close()

    with ThreadPoolExecutor(max_workers=2) as workers:
        names = list(workers.map(register, range(4)))
    assert len(set(names)) == 1
    store = Store(tmp_path)
    assert len(store.events("source.named")) == 1
    before = store.events()
    store.close()
    for path in tmp_path.glob("index.sqlite3*"):
        path.unlink()
    store = Store(tmp_path)
    assert store.reference(ref) == names[0]
    assert store.events() == before
    assert store.reference(store.put("changed bytes", "text/plain")) != names[0]
    store.close()


def test_short_names_require_grants_and_detect_alias_tampering(tmp_path):
    store = Store(tmp_path)
    agents = Agents(store)
    agents.bootstrap()
    agents.create("sol", "sol", "Check evidence", principal=Actor("astra"))
    owner, recipient = agents.path("sol"), agents.path("astra")
    ref = store.put("Private evidence", "text/plain")
    name = store.reference(ref)
    with pytest.raises(FileNotFoundError):
        resolve_path(recipient, name)
    path = store.expose(ref, owner)
    assert resolve_path(owner, name) == path
    assert resolve_path(owner, "source:" + name) == path
    assert resolve_path(owner, "source:" + ref["sha256"]) == path
    assert resolve_path(recipient, name, read_roots=[owner]) == path
    with pytest.raises(PermissionError):
        resolve_path(owner, name, write=True)
    other = store.put("Different evidence", "text/plain")
    store.expose(other, owner)
    alias = owner / "sources" / name
    alias.unlink()
    alias.symlink_to(other["sha256"])
    with pytest.raises(ValueError, match="alias differs"):
        resolve_path(owner, name)
    store.expose(ref, owner)  # Restore a derived view from authoritative registration.
    assert resolve_path(owner, name).read_text() == "Private evidence"
    store.close()


async def test_reading_handoff_shortens_metadata_preserves_prose_and_originals(tmp_path):
    store = Store(tmp_path)
    agents = Agents(store)
    agents.bootstrap()
    agents.create("sol", "sol", "Check evidence", principal=Actor("astra"))
    source, result, ref = reading(store)
    s, r = store.reference(source), store.reference(ref)
    assert s.startswith("s") and r.startswith("r")
    canonical = result.data
    store.expose(source, agents.path("sol"))
    store.expose(ref, agents.path("sol"), links=["source:" + source["sha256"]])
    delivery = Delivery(store, Jobs(store))
    turn = {
        "id": "turn",
        "scope": "sol",
        "final": store.put(
            "---\ntarget: astra\n---\nSee [the reading](source:" + r + ").", "text/plain"
        ),
        "origin": "question",
    }
    store.event("turn.state", "turn", turn, key="turn")
    job = {"id": "send", "turn": "turn"}
    await delivery.publish_message(Actor("sol"), job, {"recipient": "astra", "attachments": []})
    package = Messages(store).pending("astra")[0]
    assert store.read(package["body"]) == store.read(turn["final"])
    assert "[the reading](https://example.com/document)" in Messages(store).display(package)
    assert (agents.path("astra") / "inbox" / package["id"] / "message.view.md").is_file()
    assert resolve_path(agents.path("astra"), r).read_bytes() == canonical
    assert resolve_path(agents.path("astra"), s).read_bytes() == store.read(source)
    content = Context(store).content(package)
    text = "\n".join(p["text"] for p in content["content"] if p["type"] == "input_text")
    assert r in text and s in text and source["sha256"] not in text and ref["sha256"] not in text
    assert "A scoped conclusion" in text
    assert "Original qualification." not in text
    assert store.read(ref) == canonical
    assert not store.events("model.started")
    # A citation-shaped literal inside evidence is never rewritten.
    projected = project(
        {"source_id": result.result_id, "text": result.result_id}, store.present_reference
    )
    assert projected == {"source_id": r, "text": result.result_id}
    store.close()


def test_json_file_and_legacy_context_remain_exact(tmp_path):
    store = Store(tmp_path)
    agents = Agents(store)
    agents.bootstrap()
    ref = store.put("original", "text/plain")
    text = json.dumps({"source_id": "source:" + ref["sha256"], "text": "literal"}, indent=2)
    raw = store.put(text.encode(), "application/json")
    Messages(store).deliver(
        "user",
        "astra",
        "Read original JSON",
        message_id="m",
        attachments=[
            {
                "name": "source.json",
                "source": raw,
            }
        ],
    )
    package = Messages(store).pending("astra")[0]
    ctx = Context(store)
    assert text in [p.get("text") for p in ctx.content(package)["content"]]
    legacy = ctx.content(package, legacy_paths=True)
    assert (
        "inbox/m/attachments/000-source.json; source " + raw["sha256"]
        in legacy["content"][1]["text"]
    )
    assert store.read(raw).decode() == text
    store.close()


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://[invalid",
        "https://:fake-password@example.com",
        "https://example.com/\nbad",
    ],
)
def test_untrusted_citation_url_cannot_block_or_inject_delivery(tmp_path, url):
    store = Store(tmp_path)
    _, value, _ = reading(store)
    record = value.record()
    record["context"]["url"] = url
    ref = store.put(record)
    alias = store.reference(ref)
    body = "See [original](source:" + alias + ")."
    view, _ = citation_view(
        store, body, [{"name": "reading.json", "media": "application/json", "source": ref}]
    )
    assert view == "See [original](attachments/reading.json)."
    assert (
        store.read(ref)
        == SearchResult.create(
            "Actual question", value.record(), context={"url": url, "title": "Original source"}
        ).data
    )
    store.close()


def test_activity_reference_fields_use_short_handles_without_rewriting_notes():
    from bloom41.references import project

    full = "source:" + "a" * 64
    value = {
        "activity_trace": full,
        "previous_deltas": [full],
        "available_readings": [full],
        "operations": [{"result_refs": [full], "explanation": "Observed " + full}],
    }
    shown = project(value, lambda ref: "r42")
    assert shown["activity_trace"] == "r42"
    assert shown["previous_deltas"] == shown["available_readings"] == ["r42"]
    assert shown["operations"][0]["result_refs"] == ["r42"]
    assert shown["operations"][0]["explanation"] == "Observed " + full
