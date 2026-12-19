"""A current-state projection must not weaken durability or mutate prior receipts."""

import pytest

from bloom41.store import Store


def state(store, ident, status, scope="astra"):
    return store.event(
        "turn.state",
        ident,
        {"id": ident, "scope": scope, "status": status, "inputs": ["original"]},
        key=f"turn:{ident}:{status}",
    )


def test_current_preserves_order_filters_and_sees_external_writers(tmp_path):
    store = Store(tmp_path)
    other = Store(tmp_path)
    try:
        assert store.current("turn.state") == []
        state(store, "first", "prepared")
        state(store, "second", "prepared", "sol-a")
        assert [r["id"] for r in store.current("turn.state")] == ["first", "second"]
        state(other, "first", "completed")
        assert store.current("turn.state", scope="astra")[0]["status"] == "completed"
        assert [r["id"] for r in store.current("turn.state")] == ["first", "second"]
        assert [r["data"]["status"] for r in store.events("turn.state", "first")] == [
            "prepared",
            "completed",
        ]
    finally:
        other.close()
        store.close()


def test_current_copies_nested_values_and_only_decodes_new_events(tmp_path, monkeypatch):
    store = Store(tmp_path)
    try:
        state(store, "first", "prepared")
        exposed = store.current("turn.state")[0]
        exposed["inputs"].append("caller mutation")
        exposed["status"] = "forged"
        decode = store.decode
        decoded = []

        def observe(row):
            if row is not None:
                decoded.append(row["seq"])
            return decode(row)

        monkeypatch.setattr(store, "decode", observe)
        assert store.current("turn.state")[0]["inputs"] == ["original"]
        assert store.current("turn.state")[0]["status"] == "prepared"
        assert not decoded
        event = state(store, "first", "completed")
        decoded.clear()
        assert store.current("turn.state")[0]["status"] == "completed"
        assert decoded == [event["seq"]]
    finally:
        store.close()


def test_current_rebuild_and_new_store_recover_identical_projection(tmp_path):
    store = Store(tmp_path)
    try:
        state(store, "first", "prepared")
        state(store, "first", "completed")
        expected = store.current("turn.state")
        store.sync(rebuild=True)
        assert store.current("turn.state") == expected
    finally:
        store.close()
    reopened = Store(tmp_path)
    try:
        assert reopened.current("turn.state") == expected
    finally:
        reopened.close()


def test_current_recovers_journal_effect_after_failed_index_write(tmp_path, monkeypatch):
    store = Store(tmp_path)
    try:
        assert store.current("turn.state") == []
        index = store._index

        def fail(*_):
            raise RuntimeError("Index write failed after durable journal")

        monkeypatch.setattr(store, "_index", fail)
        with pytest.raises(RuntimeError, match="Index write"):
            state(store, "first", "prepared")
        assert store.current("turn.state") == []
        monkeypatch.setattr(store, "_index", index)
        store.sync()
        assert store.current("turn.state")[0]["status"] == "prepared"
        assert len(store.events("turn.state")) == 1
    finally:
        store.close()
