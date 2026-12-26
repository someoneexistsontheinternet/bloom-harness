"""Immutable file journal and payloads; SQLite is a rebuildable lookup cache."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid


def now():
    return datetime.now(timezone.utc).isoformat()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", value):
        raise ValueError("Expected a short identifier containing letters, digits, _ or -")
    return value


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex[:24]


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name("." + path.name + "." + uuid.uuid4().hex)
    try:
        with pending.open("xb") as stream:
            os.chmod(pending, 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
        sync_directory(path.parent)
    finally:
        pending.unlink(missing_ok=True)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Store:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.control = self.root / "control"
        self.journal = self.control / "events"
        self.objects = self.root / "artifacts/objects"
        for path in (
            self.journal,
            self.objects,
            self.root / "workspace/agents",
            self.root / "workspace/jobs",
        ):
            path.mkdir(parents=True, exist_ok=True)
        os.chmod(self.control, 0o700)
        self.db = sqlite3.connect(self.root / "index.sqlite3", timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS events(
                seq INTEGER PRIMARY KEY, key TEXT UNIQUE, kind TEXT, subject TEXT,
                at TEXT, data TEXT, path TEXT, digest TEXT);
            CREATE INDEX IF NOT EXISTS subjects ON events(kind,subject,seq);
            CREATE INDEX IF NOT EXISTS kinds ON events(kind,seq);
        """)
        self.journal_stamp = None
        self.references = {}
        self.projections = {}
        from .trace_index import TraceIndex

        self.traces = TraceIndex(self)
        self.sync()

    @contextmanager
    def locked(self):
        with (self.control / "writer.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def sync(self, rebuild=False):
        with self.locked():
            self._sync(rebuild)

    def _sync(self, rebuild=False):
        stamp = self.journal.stat().st_mtime_ns
        if not rebuild and self.journal_stamp == stamp:
            return
        with self.db:
            if rebuild:
                self.db.execute("DELETE FROM events")
                self.projections.clear()
                self.traces.reset()
            known = {r[0] for r in self.db.execute("SELECT path FROM events")}
            paths = sorted(self.journal.glob("*.json"))
            actual = {p.name for p in paths}
            if known - actual:
                raise ValueError("An indexed journal original is missing")
            for path in paths:
                if path.name in known:
                    continue
                row = json.loads(path.read_bytes())
                checksum = row.pop("digest")
                if digest(encoded(row)) != checksum:
                    raise ValueError("Journal digest mismatch: " + path.name)
                self._index(row, path.name, checksum)
        self.journal_stamp = stamp

    def _index(self, row, name, checksum):
        self.db.execute(
            "INSERT INTO events VALUES(?,?,?,?,?,?,?,?)",
            (
                row["seq"],
                row["key"],
                row["kind"],
                row["subject"],
                row["at"],
                encoded(row["data"]).decode(),
                name,
                checksum,
            ),
        )
        self.traces.project(row)

    def branch_tree(self, owner, root_turn=None):
        return self.traces.branch_tree(owner, root_turn)

    def search_traces(self, owner, query, limit=15, **scope):
        return self.traces.search_traces(owner, query, limit, **scope)

    def read_trace(self, owner, target, form="summary", **scope):
        return self.traces.read_trace(owner, target, form, **scope)

    def task_rows(self, owner, limit=None):
        return self.traces.task_rows(owner, limit)

    def entity_rows(self, owner):
        return self.traces.entity_rows(owner)

    def event(self, kind, subject, data, *, key):
        with self.locked():
            return self._event(kind, subject, data, key=key)

    def compare_and_event(self, matches, kind, subject, data, *, key):
        """Atomically check a trusted read-only state predicate and publish one event."""
        with self.locked():
            self._sync()
            if not matches():
                return None
            return self._event(kind, subject, data, key=key)

    def _event(self, kind, subject, data, *, key):
        self._sync()
        old = self.by_key(key)
        if old:
            if (old["kind"], old["subject"], old["data"]) != (kind, subject, data):
                raise ValueError("Idempotency key reused with different content")
            return old
        seq = self.db.execute("SELECT coalesce(max(seq),0)+1 FROM events").fetchone()[0]
        row = {
            "seq": seq,
            "key": key,
            "kind": kind,
            "subject": subject,
            "at": now(),
            "data": data,
        }
        row["digest"] = digest(encoded(row))
        name = f"{seq:012d}-{digest(key.encode())[:16]}.json"
        atomic(self.journal / name, encoded(row))
        # The journal is durable first. If indexing fails, leave the stamp
        # unchanged so the next sync recovers the acknowledged original.
        with self.db:
            self._index(row, name, row["digest"])
        self.journal_stamp = self.journal.stat().st_mtime_ns
        return row

    @staticmethod
    def decode(row):
        if row is None:
            return None
        result = dict(row)
        result["data"] = json.loads(result["data"])
        return result

    def by_key(self, key):
        return self.decode(self.db.execute("SELECT * FROM events WHERE key=?", (key,)).fetchone())

    def events(self, kind=None, subject=None, *, after=0):
        terms, args = ["seq>?"], [after]
        for name, value in (("kind", kind), ("subject", subject)):
            if value is not None:
                terms.append(name + "=?")
                args.append(value)
        return [
            self.decode(r)
            for r in self.db.execute(
                "SELECT * FROM events WHERE " + " AND ".join(terms) + " ORDER BY seq", args
            )
        ]

    def latest(self, kind, subject):
        row = self.db.execute(
            "SELECT * FROM events WHERE kind=? AND subject=? ORDER BY seq DESC LIMIT 1",
            (kind, subject),
        ).fetchone()
        return self.decode(row)

    def current(self, kind, **where):
        """Latest data per subject, in first-seen order, without replaying old rows.

        This is a disposable read projection. Each call sees newly indexed events,
        including other writers, and returns copies so callers cannot mutate it.
        Full historical events and original journal files remain authoritative.
        """
        cursor, values = self.projections.get(kind, (0, {}))
        for row in self.events(kind, after=cursor):
            values[row["subject"]] = row["data"]
            cursor = row["seq"]
        self.projections[kind] = cursor, values
        return [
            deepcopy(data)
            for data in values.values()
            if all(data.get(key) == value for key, value in where.items())
        ]

    def put(self, value, media="application/json"):
        data = (
            value
            if isinstance(value, bytes)
            else encoded(value)
            if media == "application/json"
            else value.encode()
            if isinstance(value, str)
            else value
        )
        checksum = digest(data)
        path = self.objects / checksum
        if not path.exists():
            from .payloads import manifest_path, read_packed

            if manifest_path(self.objects, checksum).exists():
                if read_packed(self.objects, checksum) != data:
                    raise ValueError("Immutable packed object was modified")
            else:
                atomic(path, data)
        elif digest(path.read_bytes()) != checksum:
            raise ValueError("Immutable object was modified")
        return {"sha256": checksum, "media": media, "bytes": len(data)}

    def put_payload(self, value):
        """Share large native JSON content, preserving the exact logical object."""
        from .payloads import MINIMUM, pack

        data = encoded(value)
        policy = self.latest("storage.policy", "payloads")
        if (
            len(data) < MINIMUM
            or (self.objects / digest(data)).exists()
            or (policy and policy["data"]["mode"] == "raw")
        ):
            return self.put(value)
        return pack(self.objects, data)

    def read(self, ref):
        from .payloads import read

        return read(self.objects, ref)

    def json(self, ref):
        return json.loads(self.read(ref))

    def reference(self, ref):
        """Stable workspace-wide name allocated by the authoritative journal sequence."""
        checksum = ref["sha256"] if isinstance(ref, dict) else ref.removeprefix("source:")
        if not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError("Expected a complete immutable source identity")
        if checksum in self.references:
            return self.references[checksum]
        self.sync()
        key = "source-name:" + checksum
        row = self.by_key(key)
        if not row:
            raw = self.read({"sha256": checksum})
            try:
                value = json.loads(raw)
            except (ValueError, UnicodeError):
                value = None
            reading = isinstance(value, dict) and value.get("type") == "search_result"
            row = self.event(
                "source.named",
                checksum,
                {"sha256": checksum, "prefix": "r" if reading else "s"},
                key=key,
            )
        name = row["data"]["prefix"] + str(row["seq"])
        self.references[checksum] = name
        return name

    def present_reference(self, value):
        """Unknown references remain explicit; rendering never invents source bytes."""
        if not isinstance(value, str) or not re.fullmatch(r"source:[a-f0-9]{64}", value):
            return value
        from .payloads import manifest_path

        if (
            not (self.objects / value[7:]).is_file()
            and not manifest_path(self.objects, value[7:]).is_file()
        ):
            return value
        return self.reference(value)

    def expose(self, ref, root, *, links=()):
        """Materialize an authorized, read-only source view; originals stay private."""
        directory = Path(root) / "sources"
        path = directory / ref["sha256"]
        raw = self.read(ref)
        if not path.exists() or digest(path.read_bytes()) != ref["sha256"]:
            atomic(path, raw)
        metadata = directory / (ref["sha256"] + ".json")
        previous = json.loads(metadata.read_bytes()) if metadata.exists() else {}
        name = self.reference(ref)
        value = {
            **ref,
            "reference": name,
            "links": sorted(set(previous.get("links", [])).union(links)),
        }
        if previous != value:
            atomic(metadata, encoded(value))
        alias = directory / name
        alias_metadata = directory / (name + ".json")
        if not alias_metadata.exists() or json.loads(alias_metadata.read_bytes()) != value:
            atomic(alias_metadata, encoded(value))
        if not alias.is_symlink() or os.readlink(alias) != ref["sha256"]:
            pending = directory / ("." + name + "." + uuid.uuid4().hex)
            try:
                pending.symlink_to(ref["sha256"])
                os.replace(pending, alias)
                sync_directory(directory)
            finally:
                pending.unlink(missing_ok=True)
        return path

    def close(self):
        self.db.close()
