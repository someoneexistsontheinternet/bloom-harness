"""Rebuildable task/branch metadata and unique authored text, never repeated prompts."""

import json
import re

from .store import encoded

SCHEMA = "2"


def text_fields(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from text_fields(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in {"image_url", "encrypted_content", "data", "sha256", "b64_json"}:
                yield from text_fields(item)


class TraceIndex:
    def __init__(self, store):
        self.store, self.db = store, store.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE IF NOT EXISTS branches(
                branch_id TEXT PRIMARY KEY,owner TEXT,parent_scope TEXT,forked_from_turn TEXT,
                include_response INT,terra INT,status TEXT,created_seq INT,retired_seq INT,
                question TEXT);
            CREATE INDEX IF NOT EXISTS branch_owners ON branches(owner,created_seq);
            CREATE TABLE IF NOT EXISTS turn_nodes(
                turn_id TEXT PRIMARY KEY,scope TEXT,owner TEXT,seq INT,origin TEXT,status TEXT,
                explanation_ref TEXT,final_ref TEXT,request_ref TEXT,updated_seq INT);
            CREATE INDEX IF NOT EXISTS turn_owners ON turn_nodes(owner,seq);
            CREATE TABLE IF NOT EXISTS task_index(
                owner TEXT,task_id TEXT,status TEXT,original_prompts TEXT,summary TEXT,
                updated_seq INT,created_seq INT,path TEXT,revision TEXT,checkpoint_turn TEXT,
                original_checkpoint TEXT,PRIMARY KEY(owner,task_id));
            CREATE TABLE IF NOT EXISTS entity_index(
                owner TEXT,slug TEXT,kind TEXT,aliases TEXT,summary TEXT,path TEXT,
                source TEXT,updated_seq INT,PRIMARY KEY(owner,slug));
            CREATE VIRTUAL TABLE IF NOT EXISTS trace_fts USING fts5(
                ref_id UNINDEXED,owner UNINDEXED,scope UNINDEXED,kind UNINDEXED,
                origin UNINDEXED,body,source UNINDEXED,visibility UNINDEXED,
                unavailable UNINDEXED,tokenize='unicode61');
        """)
        version = self.db.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()
        if not version or version[0] != SCHEMA:
            with self.db:
                self.reset()
                for row in self.db.execute("SELECT * FROM events ORDER BY seq").fetchall():
                    data = dict(row)
                    data["data"] = json.loads(data["data"])
                    self.project(data)
                self.db.execute(
                    "INSERT OR REPLACE INTO schema_meta VALUES('schema_version',?)", (SCHEMA,)
                )

    def reset(self):
        for name in ("branches", "turn_nodes", "trace_fts", "task_index", "entity_index"):
            self.db.execute("DELETE FROM " + name)
        self.db.execute("INSERT OR REPLACE INTO schema_meta VALUES('projected_seq','0')")

    def owner(self, scope):
        row = self.db.execute("SELECT owner FROM branches WHERE branch_id=?", (scope,)).fetchone()
        return row[0] if row else scope

    def original(self, ident):
        seen = set()
        while ident and ident not in seen:
            seen.add(ident)
            row = self.store.by_key("message-prepare:" + ident)
            if not row:
                return None
            parent = row["data"]["metadata"].get("origin")
            if not parent or parent == ident:
                return row
            ident = parent
        return None

    def body(self, source):
        if not source:
            return "", False
        try:
            raw = self.store.read(source).decode()
            if source.get("media") == "application/json":
                raw = "\n".join(text_fields(json.loads(raw)))
            return raw, False
        except FileNotFoundError:
            return "", True
        except UnicodeError:
            return "", False

    def document(self, ref, owner, scope, kind, origin, source, *, shared=False, extra=""):
        ident = int(ref[1:])
        previous = self.db.execute(
            "SELECT source,unavailable FROM trace_fts WHERE rowid=?", (ident,)
        ).fetchone()
        serialized = encoded(source).decode()
        if previous and previous["source"] == serialized and not int(previous["unavailable"]):
            return
        body, missing = self.body(source)
        self.db.execute("DELETE FROM trace_fts WHERE rowid=?", (ident,))
        self.db.execute(
            "INSERT INTO trace_fts(rowid,ref_id,owner,scope,kind,origin,body,source,visibility,unavailable) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                ref,
                owner,
                scope,
                kind,
                origin,
                extra + body,
                serialized,
                "shared" if shared else "private",
                int(missing),
            ),
        )

    def project(self, row):
        kind, scope, data, seq = row["kind"], row["subject"], row["data"], row["seq"]
        owner = self.owner(scope)
        if kind == "branch.created":
            self.db.execute(
                "INSERT OR REPLACE INTO branches VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    data["owner"],
                    data["parent_scope"],
                    data["seed"].get("turn"),
                    int(data.get("include_response", data["seed"].get("include_response", False))),
                    int(data.get("terra", True)),
                    "active",
                    seq,
                    None,
                    data["question"],
                ),
            )
        elif kind in ("branch.retired", "branch.reactivated"):
            self.db.execute(
                "UPDATE branches SET status=?,retired_seq=? WHERE branch_id=?",
                (
                    "retired" if kind == "branch.retired" else "active",
                    seq if kind == "branch.retired" else None,
                    scope,
                ),
            )
        elif kind == "turn.state":
            actor_scope = data.get("scope", data.get("agent", scope))
            owner = self.owner(actor_scope)
            self.db.execute(
                "INSERT INTO turn_nodes VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(turn_id) DO UPDATE SET "
                "status=excluded.status,origin=excluded.origin,final_ref=excluded.final_ref,"
                "request_ref=excluded.request_ref,updated_seq=excluded.updated_seq",
                (
                    data.get("id", scope),
                    actor_scope,
                    owner,
                    seq,
                    data.get("origin"),
                    data.get("status", "unknown"),
                    None,
                    encoded(data.get("final")).decode(),
                    encoded(data.get("request")).decode(),
                    seq,
                ),
            )
        elif kind == "turn.explained":
            self.db.execute(
                "UPDATE turn_nodes SET explanation_ref=? WHERE turn_id=?",
                (encoded(data["explanation"]).decode(), data["turn"]),
            )
            node = self.db.execute(
                "SELECT seq FROM turn_nodes WHERE turn_id=?", (data["turn"],)
            ).fetchone()
            if node:
                self.document(
                    "t" + str(node[0]),
                    owner,
                    scope,
                    "explanation",
                    data.get("origin"),
                    data["explanation"],
                    shared=True,
                )
        elif kind == "message.prepared":
            sender, recipient, meta = data["sender"], data["recipient"], data["metadata"]
            source = self.original(meta.get("origin") or data["id"])
            origin = source["subject"] if source else meta.get("origin") or data["id"]
            if data["kind"] == "message" and not sender.startswith(("tool:", "terra-")):
                public_owner = self.owner(recipient if sender == "user" else sender)
                self.document(
                    "m" + str(seq),
                    public_owner,
                    sender,
                    "message",
                    origin,
                    data["body"],
                    shared=True,
                )
                role = self.store.latest("agent.created", self.owner(recipient))
                principal = self.owner(recipient)
                instruction = (
                    sender == "user" or sender == "astra" and role and role["data"]["role"] == "sol"
                )
                if instruction and role and role["data"]["role"] in ("astra", "sol"):
                    previous = self.db.execute(
                        "SELECT * FROM task_index WHERE owner=? AND task_id=?", (principal, origin)
                    ).fetchone()
                    prompts = json.loads(previous["original_prompts"]) if previous else []
                    for ref in ((source or row)["data"]["body"], data["body"]):
                        if ref not in prompts:
                            prompts.append(ref)
                    self.db.execute(
                        "INSERT INTO task_index VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,task_id) DO UPDATE SET "
                        "original_prompts=excluded.original_prompts,updated_seq=excluded.updated_seq",
                        (
                            principal,
                            origin,
                            "active",
                            encoded(prompts).decode(),
                            "",
                            seq,
                            seq,
                            None,
                            None,
                            None,
                            None,
                        ),
                    )
        elif kind == "task.indexed":
            principal = data["owner"]
            old = self.db.execute(
                "SELECT * FROM task_index WHERE owner=? AND task_id=?", (principal, scope)
            ).fetchone()
            old = dict(old) if old else {}
            original = data.get("original_prompts")
            if original is None:
                original = json.loads(old.get("original_prompts", "[]"))
            values = {**old, **data}
            self.db.execute(
                "INSERT OR REPLACE INTO task_index VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    principal,
                    scope,
                    values.get("status", "active"),
                    encoded(original).decode(),
                    values.get("summary", ""),
                    seq,
                    old.get("created_seq", seq),
                    values.get("path"),
                    values.get("revision"),
                    values.get("checkpoint_turn"),
                    values.get("original_checkpoint"),
                ),
            )
        elif kind == "memory.accepted":
            path = data["path"]
            self.document(
                "n" + str(seq),
                scope,
                scope,
                "memory",
                data.get("task", {}).get("task_id"),
                data["source"],
                shared=path.startswith("memory/L1/"),
                extra="Recorded memory revision v" + str(seq) + " at " + path + ":\n",
            )
            if data.get("task"):
                task = {**data["task"], "owner": scope, "revision": "v" + str(seq)}
                self.project(
                    {**row, "kind": "task.indexed", "subject": task["task_id"], "data": task}
                )
            if path.startswith("memory/entities/") and path.endswith(".md"):
                slug = path[len("memory/entities/") : -3]
                body, _ = self.body(data["source"])
                title = next(
                    (line.lstrip("# ") for line in body.splitlines() if line.strip()), slug
                )
                self.db.execute(
                    "INSERT OR REPLACE INTO entity_index VALUES(?,?,?,?,?,?,?,?)",
                    (
                        scope,
                        slug,
                        "entity",
                        encoded(data.get("aliases", [slug])).decode(),
                        title,
                        path,
                        encoded(data["source"]).decode(),
                        seq,
                    ),
                )
        elif kind == "job.state" and data["status"] == "completed" and data.get("result"):
            if data.get("name") in {
                "trace_tree",
                "trace_search",
                "trace_read",
                "recall_memory",
                "read_result",
            }:
                self.db.execute(
                    "INSERT OR REPLACE INTO schema_meta VALUES('projected_seq',?)", (str(seq),)
                )
                return  # Retrieval re-exposes existing contributions; do not index it recursively.
            # Original job output once; native requests/history are never expanded into FTS.
            actor_scope = data.get("branch") or data["agent"]
            created = self.store.by_key("job:" + data["id"])
            self.document(
                "j" + str(created["seq"] if created else seq),
                data["agent"],
                actor_scope,
                "tool",
                data.get("origin"),
                data["result"],
                extra=data["name"] + "\n",
            )
        self.db.execute("INSERT OR REPLACE INTO schema_meta VALUES('projected_seq',?)", (str(seq),))

    def resolve_turn(self, target):
        if isinstance(target, str) and re.fullmatch(r"t\d+", target):
            row = self.db.execute(
                "SELECT * FROM turn_nodes WHERE seq=?", (int(target[1:]),)
            ).fetchone()
        else:
            row = self.db.execute("SELECT * FROM turn_nodes WHERE turn_id=?", (target,)).fetchone()
        return dict(row) if row else None

    def branch_tree(self, owner, root_turn=None):
        branches = [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM branches WHERE owner=? ORDER BY created_seq", (owner,)
            )
        ]
        turns = [
            dict(r)
            for r in self.db.execute(
                "SELECT turn_id,scope,seq,origin,status FROM turn_nodes WHERE owner=? ORDER BY seq",
                (owner,),
            )
        ]
        if root_turn:
            root = self.resolve_turn(root_turn)
            if not root or root["owner"] != owner:
                raise PermissionError("Checkpoint is outside this owner tree")
            scopes = {root["scope"]}
            selected = []
            for branch in branches:
                if branch["forked_from_turn"] == root["turn_id"] or branch["parent_scope"] in {
                    b["branch_id"] for b in selected
                }:
                    selected.append(branch)
                    scopes.add(branch["branch_id"])
            branches = selected
            turns = [t for t in turns if t["scope"] in scopes and t["seq"] >= root["seq"]]
        for turn in turns:
            turn["checkpoint"] = "t" + str(turn["seq"])
        return {"owner": owner, "branches": branches, "turns": turns}

    def search_traces(self, owner, query, limit=15, *, shared=False):
        words = re.findall(r"\w+", query, re.UNICODE)
        if not words:
            return []
        match = " OR ".join('"' + word.replace('"', '""') + '"' for word in words)
        sql = "SELECT ref_id,scope,kind,origin,snippet(trace_fts,5,'[',']','…',40) AS excerpt FROM trace_fts WHERE trace_fts MATCH ? AND owner=?"
        if shared:
            sql += " AND visibility='shared'"
        sql += " ORDER BY rank LIMIT ?"
        return [dict(r) for r in self.db.execute(sql, (match, owner, max(1, min(int(limit), 100))))]

    def read_trace(self, owner, target, form="summary", *, shared=False):
        if form not in ("summary", "raw"):
            raise ValueError("Choose summary or raw")
        if shared and form == "raw":
            raise PermissionError("Raw native history includes private owner memory")
        turn = self.resolve_turn(target)
        if turn:
            if turn["owner"] != owner:
                raise PermissionError("Turn belongs to another owner")
            if form == "raw":
                history = self.store.by_key("turn-history:" + turn["turn_id"])
                return {
                    "turn": turn["turn_id"],
                    "request": self.store.json(json.loads(turn["request_ref"])),
                    "history": self.store.json(history["data"]["items"]) if history else [],
                    "status": turn["status"],
                }
            result = {k: turn[k] for k in ("scope", "origin", "status")}
            result["checkpoint"] = "t" + str(turn["seq"])
            for field in ("explanation_ref", "final_ref"):
                ref = json.loads(turn[field]) if turn[field] else None
                if ref:
                    result[field.removesuffix("_ref")] = self.body(ref)[0]
            return result
        if not isinstance(target, str) or not re.fullmatch(r"[tmjn]\d+", target):
            raise ValueError("Use a checkpoint or trace handle returned by tree/search")
        document = self.db.execute(
            "SELECT * FROM trace_fts WHERE rowid=? AND ref_id=? AND owner=?",
            (int(target[1:]), target, owner),
        ).fetchone()
        if not document or shared and document["visibility"] != "shared":
            raise PermissionError("Trace is not available in this owner scope")
        if document["unavailable"]:
            return {"trace": target, "unavailable": True, "reason": "Original source is offline"}
        return {
            "trace": target,
            "kind": document["kind"],
            "scope": document["scope"],
            "origin": document["origin"],
            "text": document["body"],
        }

    def task_rows(self, owner, limit=None):
        sql = "SELECT * FROM task_index WHERE owner=? ORDER BY updated_seq DESC,task_id"
        rows = self.db.execute(
            sql + (" LIMIT ?" if limit is not None else ""),
            (owner, int(limit)) if limit is not None else (owner,),
        )
        return [{**dict(r), "original_prompts": json.loads(r["original_prompts"])} for r in rows]

    def entity_rows(self, owner):
        return [
            {**dict(r), "aliases": json.loads(r["aliases"]), "source": json.loads(r["source"])}
            for r in self.db.execute(
                "SELECT * FROM entity_index WHERE owner=? ORDER BY slug", (owner,)
            )
        ]
