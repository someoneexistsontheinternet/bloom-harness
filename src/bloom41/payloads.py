"""Lossless shared JSON fragments; logical object hashes and receipts never change."""

from contextlib import contextmanager
import fcntl
import gzip
import json
import re
import shutil

from .store import atomic, digest, encoded, sync_directory, uid

FORMAT = "json-fragments-v1"
CHUNK = 65536
INLINE = 2048
MINIMUM = 8192


def checksum(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise ValueError("Invalid payload digest")
    return value


def manifest_path(objects, ident):
    return objects.parent / "payloads/manifests" / (checksum(ident) + ".json")


def block_path(objects, ident):
    return objects.parent / "payloads/blocks" / (checksum(ident) + ".gz")


def fragments(value):
    """Split at native items/content so appends and routing IDs do not shift evidence."""
    if isinstance(value, dict):
        yield b"{"
        for n, key in enumerate(sorted(value)):
            yield (b"," if n else b"") + encoded(key) + b":"
            if key in ("input", "output", "content", "response"):
                yield from fragments(value[key])
            else:
                yield encoded(value[key])
        yield b"}"
    elif isinstance(value, list):
        yield b"["
        for n, item in enumerate(value):
            if n:
                yield b","
            yield from fragments(item)
        yield b"]"
    else:
        yield encoded(value)


def read_packed(objects, ident):
    manifest = json.loads(manifest_path(objects, ident).read_bytes())
    if manifest.get("format") != FORMAT or manifest.get("sha256") != ident:
        raise ValueError("Invalid payload manifest")
    pieces = []
    for part in manifest["parts"]:
        if isinstance(part, str):
            pieces.append(part.encode())
        else:
            if not 0 < part["bytes"] <= CHUNK:
                raise ValueError("Invalid payload block length")
            with gzip.open(block_path(objects, part["sha256"]), "rb") as stream:
                data = stream.read(CHUNK + 1)
            if len(data) != part["bytes"] or digest(data) != part["sha256"]:
                raise ValueError("Payload block digest/length mismatch")
            pieces.append(data)
    data = b"".join(pieces)
    if len(data) != manifest["bytes"] or digest(data) != ident:
        raise ValueError("Reconstructed payload digest/length mismatch")
    return data


def read(objects, ref):
    ident = checksum(ref["sha256"])
    raw = objects / ident
    data = raw.read_bytes() if raw.exists() else read_packed(objects, ident)
    if digest(data) != ident:
        raise ValueError("Immutable source digest mismatch")
    return data


def pack(objects, data, *, retire=False):
    """Publish verified fragments before removing any explicitly selected raw copy."""
    ident = digest(data)
    path = manifest_path(objects, ident)
    if not path.exists():
        value = json.loads(data)
        if encoded(value) != data:
            raise ValueError("Only canonical JSON is eligible; original bytes retained")
        parts = []

        def append(piece):
            if len(piece) < INLINE:
                if piece:
                    parts.append(piece.decode())
                return
            for offset in range(0, len(piece), CHUNK):
                block = piece[offset : offset + CHUNK]
                name = digest(block)
                target = block_path(objects, name)
                if not target.exists():
                    atomic(target, gzip.compress(block, compresslevel=6, mtime=0))
                parts.append({"sha256": name, "bytes": len(block)})

        pending = bytearray()
        for fragment in fragments(value):
            if len(fragment) >= INLINE:
                append(bytes(pending))
                pending.clear()
                append(fragment)
            else:
                pending.extend(fragment)
                if len(pending) >= CHUNK:
                    append(bytes(pending))
                    pending.clear()
        append(bytes(pending))
        atomic(
            path, encoded({"format": FORMAT, "sha256": ident, "bytes": len(data), "parts": parts})
        )
    # This deliberately reads the packed representation even while raw bytes exist.
    if read_packed(objects, ident) != data:
        raise ValueError("Payload round trip changed original bytes")
    raw = objects / ident
    if retire and raw.exists():
        if raw.read_bytes() != data:
            raise ValueError("Original payload changed during packing")
        raw.unlink()
        sync_directory(objects)
    return {"sha256": ident, "media": "application/json", "bytes": len(data)}


def stats(store):
    directory = store.objects.parent / "payloads"
    manifests = list((directory / "manifests").glob("*.json"))
    files = [*manifests, *(directory / "blocks").glob("*.gz")]
    return {
        "format": FORMAT,
        "payloads": len(manifests),
        "blocks": len(files) - len(manifests),
        "logical_bytes": sum(json.loads(p.read_bytes())["bytes"] for p in manifests),
        "stored_bytes": sum(p.stat().st_size for p in files),
        "allocated_bytes": sum(p.stat().st_blocks * 512 for p in files),
        "raw_copies": sum((store.objects / p.stem).exists() for p in manifests),
        "policy": (store.latest("storage.policy", "payloads") or {})
        .get("data", {})
        .get("mode", "packed"),
    }


@contextmanager
def idle(store, *, action="storage maintenance"):
    with (store.control / "runtime.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Stop the workspace runner before " + action) from exc
        yield


def maintain(store, operation):
    """Explicit offline migration/rollback; incomplete attempts safely resume."""
    if operation == "status":
        return stats(store)
    if operation not in ("pack", "materialize"):
        raise ValueError("Unknown storage operation")
    with idle(store):
        before = stats(store)
        if operation == "materialize":
            needed = sum(
                json.loads(path.read_bytes())["bytes"]
                for path in (store.objects.parent / "payloads/manifests").glob("*.json")
                if not (store.objects / path.stem).exists()
            )
            if shutil.disk_usage(store.root).free < needed + 512 * 1024**2:
                raise OSError("Insufficient free space to restore all raw payloads safely")
        store.event(
            "storage.policy",
            "payloads",
            {"mode": "raw" if operation == "materialize" else "packed"},
            key=uid("storage-policy"),
        )
        ident = uid("storage")
        store.event("storage.started", ident, {"operation": operation, "before": before}, key=ident)
        count = removed = 0
        if operation == "pack":
            selected = {}
            for kind, fields in (
                ("model.started", ("request",)),
                ("model.retry", ("request",)),
                ("model.completed", ("response", "trace")),
                ("model.failed", ("trace",)),
                ("context.view", ("request",)),
                ("context.snapshot", ("prefix", "original")),
                ("context.working", ("prefix",)),
                ("context.compaction_plan", ("request",)),
                ("history.appended", ("items",)),
            ):
                for row in store.events(kind):
                    for field in fields:
                        ref = row["data"].get(field)
                        if ref and ref["media"] == "application/json" and ref["bytes"] >= MINIMUM:
                            selected[ref["sha256"]] = ref
            for ref in selected.values():
                data = store.read(ref)
                had_raw = (store.objects / ref["sha256"]).exists()
                pack(store.objects, data, retire=True)
                removed += len(data) if had_raw else 0
                count += 1
        else:
            for path in sorted((store.objects.parent / "payloads/manifests").glob("*.json")):
                data = read_packed(store.objects, path.stem)
                target = store.objects / path.stem
                if target.exists():
                    if target.read_bytes() != data:
                        raise ValueError("Raw object disagrees with packed original")
                else:
                    atomic(target, data)
                count += 1
        result = {
            "operation": operation,
            "verified": count,
            "retired_raw_bytes": removed,
            "before": before,
            "after": stats(store),
        }
        store.event("storage.completed", ident, result, key=ident + ":completed")
        return result
