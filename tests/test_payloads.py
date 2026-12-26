import base64
import fcntl
import json
import random

import pytest

from bloom41.agents import Actor
from bloom41.models import Models
from bloom41.payloads import block_path, maintain, manifest_path, pack, read_packed, stats
from bloom41.store import Store, encoded
from test_models_context import Scripted, reply


def source():
    return base64.b64encode(random.Random(27).randbytes(80000)).decode()


def request():
    return {
        "instructions": "Stable instructions " * 1000,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": "Exact Unicode: 中文 ↪ café\n" * 2000},
                    {
                        "type": "input_image",
                        "image_url": "data:image/png;base64," + source(),
                        "detail": "high",
                    },
                ],
            }
        ],
        "tools": [{"name": "example", "parameters": {"type": "object"}}],
        "reasoning": {"effort": "medium"},
    }


def test_native_request_round_trip_shared_images_and_no_raw_rematerialization(tmp_path):
    store = Store(tmp_path)
    first = request()
    a = store.put_payload(first)
    second = {**first, "input": [*first["input"], {"role": "user", "content": "Another question"}]}
    b = store.put_payload(second)
    try:
        for value, ref in ((first, a), (second, b)):
            assert store.read(ref) == encoded(value)
            assert store.put(value) == ref
            assert not (store.objects / ref["sha256"]).exists()
        left, right = [
            json.loads(manifest_path(store.objects, r["sha256"]).read_bytes()) for r in (a, b)
        ]
        blocks = lambda m: {p["sha256"] for p in m["parts"] if isinstance(p, dict)}
        assert blocks(left) <= blocks(right)
        footprint = stats(store)
        assert footprint["stored_bytes"] < footprint["logical_bytes"] / 2
        named = store.reference(a)
        assert store.present_reference("source:" + a["sha256"]) == named
        assert store.expose(a, tmp_path / "authorized").read_bytes() == encoded(first)
    finally:
        store.close()


def test_response_output_reuses_native_history_fragments(tmp_path):
    store = Store(tmp_path)
    response = reply(source())
    try:
        a = store.put_payload(response)
        b = store.put_payload({"input": response["output"], "model": "fixture"})
        assert store.json(a) == response
        assert store.json(b)["input"] == response["output"]
        assert stats(store)["blocks"] == 2  # The large same output string is stored only once.
    finally:
        store.close()


def test_corrupt_block_never_retires_an_original(tmp_path):
    store = Store(tmp_path)
    raw = store.put(request())
    try:
        pack(store.objects, store.read(raw))
        manifest = json.loads(manifest_path(store.objects, raw["sha256"]).read_bytes())
        block = next(p for p in manifest["parts"] if isinstance(p, dict))
        block_path(store.objects, block["sha256"]).write_bytes(b"invalid gzip")
        with pytest.raises((ValueError, OSError)):
            pack(store.objects, store.read(raw), retire=True)
        assert (store.objects / raw["sha256"]).read_bytes() == encoded(request())
    finally:
        store.close()


def test_interrupted_manifest_publication_recovers_with_original_identity(tmp_path, monkeypatch):
    import bloom41.payloads as payloads

    store = Store(tmp_path)
    raw = store.put(request())
    write = payloads.atomic

    def interrupted(path, data):
        if path.suffix == ".json":
            raise OSError("Simulated stop before manifest publication")
        write(path, data)

    try:
        monkeypatch.setattr(payloads, "atomic", interrupted)
        with pytest.raises(OSError):
            pack(store.objects, store.read(raw), retire=True)
        assert (store.objects / raw["sha256"]).exists()
        monkeypatch.setattr(payloads, "atomic", write)
        assert pack(store.objects, store.read(raw), retire=True) == raw
        assert read_packed(store.objects, raw["sha256"]) == encoded(request())
    finally:
        store.close()


async def test_maintenance_and_old_reader_restore_preserve_purchases_and_reindex(tmp_path):
    store = Store(tmp_path)
    provider = Scripted(reply(source()))
    models = Models(store, provider)
    models.grant(1)
    value = await models.call(Actor("astra"), request(), call_id="one")
    original = store.events("model.completed")[0]
    try:
        assert store.json(original["data"]["response"]) == value
        assert await models.call(Actor("astra"), request(), call_id="one") == value
        assert len(provider.requests) == 1
        assert maintain(store, "materialize")["after"]["raw_copies"] >= 2
        for event, field in ((store.events("model.started")[0], "request"), (original, "response")):
            ref = event["data"][field]
            assert (store.objects / ref["sha256"]).read_bytes() == store.read(ref)
        assert maintain(store, "pack")["after"]["raw_copies"] == 0
        store.sync(rebuild=True)
        assert store.events("model.completed")[0] == original
    finally:
        store.close()
    reopened = Store(tmp_path)
    try:
        assert (
            await Models(reopened, provider).call(Actor("astra"), request(), call_id="one") == value
        )
        assert len(provider.requests) == 1
    finally:
        reopened.close()


def test_maintenance_rejects_live_runner_and_retains_noncanonical_json(tmp_path):
    store = Store(tmp_path)
    try:
        with (store.control / "runtime.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with pytest.raises(RuntimeError, match="Stop the workspace runner"):
                maintain(store, "pack")
        raw = store.put(b'{ "spacing": "preserved" }')
        with pytest.raises(ValueError, match="canonical"):
            pack(store.objects, store.read(raw), retire=True)
        assert store.read(raw) == b'{ "spacing": "preserved" }'
    finally:
        store.close()


def test_materialized_context_snapshots_are_repacked_without_changing_receipts(tmp_path):
    store = Store(tmp_path)
    originals = []
    try:
        for kind, field in (
            ("context.snapshot", "prefix"),
            ("context.snapshot", "original"),
            ("context.working", "prefix"),
            ("context.compaction_plan", "request"),
        ):
            value = {**request(), "fixture": kind + ":" + field}
            ref = store.put_payload(value)
            event = store.event(kind, "astra", {field: ref}, key=kind + ":" + field)
            originals.append((store.by_key(event["key"]), field, encoded(value)))
        assert maintain(store, "materialize")["after"]["raw_copies"] == 4
        assert maintain(store, "pack")["after"]["raw_copies"] == 0
        for event, field, expected in originals:
            assert store.by_key(event["key"]) == event
            assert store.read(event["data"][field]) == expected
    finally:
        store.close()
