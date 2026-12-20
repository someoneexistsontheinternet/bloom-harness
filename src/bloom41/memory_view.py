"""Receipt-backed Markdown memory views; publication and actual exposure stay distinct."""

from copy import deepcopy
import difflib
import json
from pathlib import Path, PurePosixPath
import re

from .agents import Actor, Agents
from .evidence import SearchResult
from .memory import Memory, Records, Repository, configure
from .references import MENTION
from .reports import private_sources
from .store import digest, encoded
from .tasks import Tasks
from .tool import resolve_path


TASK = "Working task: "
MARKER = re.compile(r'"memory_view"\s*:\s*"mv(\d+)"')


class MemoryView:
    def __init__(self, store):
        self.store = store
        self.memory = Memory(store)
        self.agents = Agents(store)

    def enabled(self):
        return configure(self.store) == "semantic"

    def identity(self, actor):
        owner = self.memory.owner(actor)
        if self.agents.get(actor)["role"] == "terra":
            return "Memory of " + owner + " is available by reference."
        if self.agents.get(actor)["role"] not in ("astra", "sol"):
            return "Memory is available through its persistent owner."
        return (
            "Memory repository: "
            + owner
            + " @ "
            + Repository(self.store, owner).version()["revision"]
        )

    def states(self, owner, *, paths=None, task=None):
        key = ("memory-files", owner)
        cursor, files, tasks = self.store.projections.get(key, (0, {}, {}))
        rows = [
            *self.store.events("memory.initialized", owner, after=cursor),
            *self.store.events("memory.published", owner, after=cursor),
        ]
        for row in sorted(rows, key=lambda row: row["seq"]):
            for path, source in row["data"]["files"].items():
                files[path] = {
                    "owner": owner,
                    "path": path,
                    "source": source,
                    "revision": "m" + str(row["seq"]),
                    "editor": row["data"].get("editor", owner),
                }
                parts = PurePosixPath(path).parts
                if len(parts) > 2 and parts[0] == "L1":
                    tasks.setdefault(parts[1], set()).add(path)
            cursor = row["seq"]
        self.store.projections[key] = cursor, files, tasks
        selected = (
            files
            if paths is None and task is None
            else {
                name: files[name]
                for name in set(paths or ()) | tasks.get(task, set())
                if name in files
            }
        )
        return deepcopy(selected)

    @staticmethod
    def task(items):
        for item in reversed(items):
            content = item.get("content")
            if (
                item.get("role") == "developer"
                and isinstance(content, str)
                and content.startswith(TASK)
            ):
                return content[len(TASK) :].strip()
        return None

    def task_update(self, actor, items, task):
        if self.agents.get(actor)["role"] not in ("astra", "sol") or not task:
            return []
        policy = (
            "Task focus: new user instructions or a newer owner assignment change the default task. "
            "Late reports keep their original provenance without switching that focus. "
            "To work on an older assigned task, set task: <task ID or original instruction ID> "
            "in your final-field YAML header; it scopes this response's actions and message, "
            "without cancelling other work or changing the default task. A header alone sends "
            "no message. Omit task for ordinary work on the current task."
        )
        updates = []
        if not any(i.get("role") == "developer" and i.get("content") == policy for i in items):
            updates.append({"role": "developer", "content": policy})
        if self.task(items) != task:
            updates.append(
                {"role": "developer", "content": TASK + Tasks(self.store).get(task)["id"]}
            )
        return updates

    def receipt(self, text):
        row = self.store.by_key("memory-view:" + digest(text.encode()))
        return row if row and row["kind"] == "memory.view" else None

    def seen(self, items):
        known = {}
        for item in items:
            content = item.get("content")
            texts = (
                [content]
                if isinstance(content, str)
                else [p.get("text", "") for p in content or [] if isinstance(p, dict)]
            )
            for text in texts:
                rows = []
                if text.startswith(("Memory ", "Historical memory ")):
                    row = self.receipt(text)
                    if row:
                        rows.append(row)
                else:
                    # Tool result wrappers can JSON-escape the actual full view.
                    for seq in MARKER.findall(text.replace('\\"', '"')):
                        row = self.store.at(int(seq))
                        if not row or row["kind"] != "memory.view":
                            continue
                        raw = self.store.read(row["data"]["rendered"]).decode()
                        variants = [raw]
                        for ascii_only in (False, True):
                            escaped = json.dumps(raw, ensure_ascii=ascii_only)
                            variants.extend(
                                [escaped[1:-1], json.dumps(escaped, ensure_ascii=ascii_only)[1:-1]]
                            )
                        if any(value in text for value in variants):
                            rows.append(row)
                for row in rows:
                    data = row["data"]
                    if not data["current"]:
                        continue
                    key = data["owner"] + "/" + data["path"]
                    if (
                        data.get("base") is not None
                        and known.get(key, {}).get("source") != data["base"]
                    ):
                        continue
                    known[key] = {
                        "source": data["source"],
                        "revision": data["revision"],
                        "view": "mv" + str(row["seq"]),
                    }
        return known

    def actor(self, scope):
        branch = self.store.latest("branch.created", scope)
        actor = Actor(branch["data"]["owner"], scope) if branch else Actor(scope)
        self.agents.get(actor)
        return actor

    def evidence(self, actor, record, text):
        """Reuse ordinary source grants, without a message, reader or new wake."""
        refs = list(dict.fromkeys(MENTION.findall(text)))
        if not refs:
            return []
        scopes = [actor.scope, record.get("editor"), record["owner"]]
        parts = PurePosixPath(record["path"]).parts
        if len(parts) == 4 and parts[0] == "L1" and parts[2] in ("tasks", "claims"):
            try:
                metadata, _ = Records(self.store).values({"text": text})
                if metadata["task"] == parts[1] and metadata["id"] + ".md" == parts[-1]:
                    scopes.append(metadata["created_by"])
            except (ValueError, KeyError):
                pass
        private = private_sources(self.store)

        def collect(sender, ref, graph, *, transferring):
            path = resolve_path(
                self.agents.path(sender), ref, read_roots=self.agents.read_roots(sender)
            )
            metadata = json.loads(path.with_name(path.name + ".json").read_bytes())
            checksum = metadata["sha256"]
            if transferring and checksum in private:
                raise PermissionError("Private research source")
            if checksum in graph:
                return
            links = list(metadata.get("links", []))
            reading = (
                SearchResult.maybe(path.read_bytes())
                if metadata.get("media") == "application/json"
                else None
            )
            if reading:
                links += reading.record()["reference_files"]
            graph[checksum] = {
                "source": {k: metadata[k] for k in ("sha256", "media", "bytes")},
                "links": list(dict.fromkeys(links)),
            }
            for link in graph[checksum]["links"]:
                collect(sender, link, graph, transferring=transferring)

        missing = []
        for ref in refs:
            available = False
            for scope in dict.fromkeys(scope for scope in scopes if scope):
                try:
                    sender, graph = self.actor(scope), {}
                    collect(sender, ref, graph, transferring=sender != actor)
                    if sender != actor:
                        for value in graph.values():
                            data = {
                                "recipient": actor.scope,
                                "memory_owner": record["owner"],
                                "path": record["path"],
                                "revision": record["revision"],
                                **value,
                            }
                            key = "memory-source-grant:" + digest(encoded(data))
                            intent = self.store.event(
                                "source.grant_prepared", actor.scope, data, key=key
                            )
                            self.store.expose(
                                value["source"], self.agents.path(actor), links=value["links"]
                            )
                            self.store.event(
                                "source.granted",
                                actor.scope,
                                {"intent": intent["key"]},
                                key=key + ":done",
                            )
                    available = True
                    break
                except (ValueError, OSError, PermissionError, KeyError, TypeError):
                    continue
            if not available:
                missing.append(ref)
        return missing

    def reference_files(self, actor, text):
        """Explicit note snapshots carry usable public dependencies, not private history."""
        private = private_sources(self.store)

        def check(ref, seen):
            path = resolve_path(
                self.agents.path(actor), ref, read_roots=self.agents.read_roots(actor)
            )
            metadata = json.loads(path.with_name(path.name + ".json").read_bytes())
            if metadata["sha256"] in private:
                raise PermissionError("Private memory dependency")
            if metadata["sha256"] in seen:
                return
            seen.add(metadata["sha256"])
            links = list(metadata.get("links", []))
            reading = (
                SearchResult.maybe(path.read_bytes())
                if metadata.get("media") == "application/json"
                else None
            )
            if reading:
                links += reading.record()["reference_files"]
            for link in dict.fromkeys(links):
                check(link, seen)

        result = []
        for ref in dict.fromkeys(MENTION.findall(text)):
            try:
                check(ref, set())
                result.append(ref)
            except (ValueError, OSError, KeyError, TypeError):
                continue
        return result

    def frame(self, actor, record, *, previous=None, current=True):
        self.memory.authorize(actor, record["owner"], record["path"])
        source = record["source"]
        body = (
            "This memory file was deleted."
            if source is None
            else Repository(self.store, record["owner"]).read(record["path"], record["revision"])[
                "text"
            ]
        )
        if source is not None and digest(body.encode()) != source["sha256"]:
            raise ValueError("Memory view differs from its acknowledged Git content")
        missing = self.evidence(actor, record, body) if source else []
        base = None
        display = body or "This memory file is empty."
        if previous and previous["source"] and source and current:
            old = self.store.read(previous["source"]).decode()
            diff = "\n".join(
                difflib.unified_diff(
                    old.splitlines(),
                    body.splitlines(),
                    fromfile=previous["revision"],
                    tofile=record["revision"],
                    n=2,
                    lineterm="",
                )
            )
            if diff and len(diff) + 24 < len(display):
                display = "```diff\n" + diff + "\n```"
                base = previous["source"]
        text = (
            ("Memory " if current else "Historical memory ")
            + record["owner"]
            + "/"
            + record["path"]
            + " @ "
            + record["revision"]
            + "\n\n"
            + display
        )
        if missing:
            text += "\n\nReferenced evidence not fully available here: " + ", ".join(missing) + "."
        data = {
            "owner": record["owner"],
            "path": record["path"],
            "revision": record["revision"],
            "source": source,
            "base": base,
            "current": current,
            "rendered": self.store.put(text, "text/markdown"),
        }
        row = self.store.event(
            "memory.view", record["owner"], data, key="memory-view:" + digest(text.encode())
        )
        return {"role": "developer", "content": text}, "mv" + str(row["seq"])

    def updates(self, actor, items, task=None):
        if not self.enabled() or self.agents.get(actor)["role"] not in ("astra", "sol"):
            return []
        task = task or self.task(items)
        known, updates = self.seen(items), []
        recall_policy = self.store.by_key("memory-recall-policy:independent")
        if recall_policy and recall_policy["data"]["legacy_context"]:
            notice = "Recall policy update: independent owners and focused queries can use Luna; the old shared one-call limit is removed. Identical queries over unchanged notes reuse results across forks. Per-call safeguards and the run's purchase allowance still apply."
            if not any(item.get("content") == notice for item in items):
                updates.append({"role": "developer", "content": notice})
        migration = self.store.by_key("memory-migration-activated")
        if migration:
            from .memory_guidance import SEMANTIC

            policy = (
                "Memory format activated at "
                + migration["subject"]
                + ". This supersedes older memory-edit instructions; existing requests remain immutable.\n\n"
                + SEMANTIC
            )
            if not any(item.get("content") == policy for item in items):
                updates.append({"role": "developer", "content": policy})
        recalled = {}
        if task and Tasks(self.store).member(actor, task):
            cache_key = ("recalled-memory", actor.agent)
            cursor, by_task = self.store.projections.get(cache_key, (0, {}))
            for row in self.store.events("memory.recalled", actor.agent, after=cursor):
                for selected in row["data"]["paths"]:
                    by_task.setdefault(row["data"]["task"], {}).setdefault(
                        selected["owner"], set()
                    ).add(selected["path"])
                cursor = row["seq"]
            self.store.projections[cache_key] = cursor, by_task
            recalled = by_task.get(task, {})
        owners = [a["id"] for a in self.agents.all() if a["role"] in ("astra", "sol")]
        for owner in [*owners, "shared"]:
            for path, record in self.states(
                owner, paths=["L0.md", "L1/legacy.md", *recalled.get(owner, ())], task=task
            ).items():
                selected = (
                    (path in ("L0.md", "L1/legacy.md") and owner in (actor.agent, "shared"))
                    or (task and path.startswith("L1/" + task + "/"))
                    or path in recalled.get(owner, ())
                )
                if not selected:
                    continue
                try:
                    self.memory.authorize(actor, owner, path)
                except PermissionError:
                    continue
                prior = known.get(owner + "/" + path)
                if prior and prior["source"] == record["source"]:
                    continue
                if not prior and (record["source"] is None or record["source"]["bytes"] == 0):
                    continue
                item, _ = self.frame(actor, record, previous=prior)
                updates.append(item)
        return updates

    def read_result(self, actor, owner, path, revision=None):
        note = self.memory.read(actor, owner, path, revision)
        path = note["path"]
        live = self.states(owner, paths=[path]).get(path)
        current = bool(
            live
            and live["source"]
            and live["source"]["sha256"] == digest(note["text"].encode())
            and int(note["revision"][1:]) >= int(live["revision"][1:])
        )
        record = {
            "owner": owner,
            "path": path,
            "revision": note["revision"],
            "source": self.store.put(note["text"], "text/markdown"),
            "editor": (live or {}).get("editor", owner),
        }
        item, ident = self.frame(actor, record, current=current)
        return {
            "owner": owner,
            "path": path,
            "revision": note["revision"],
            "text": item["content"],
            "memory_view": ident,
            "reference_files": self.reference_files(actor, note["text"]),
        }

    def tool_text(self, value):
        if not isinstance(value, dict) or not re.fullmatch(
            r"mv\d+", str(value.get("memory_view", ""))
        ):
            return None
        row = self.store.at(int(value["memory_view"][2:]))
        if row and row["kind"] == "memory.view":
            text = self.store.read(row["data"]["rendered"]).decode()
            if value.get("text") == text:
                return text
        return None

    def file_text(self, actor, value):
        """Recognize only complete exact reads of an acknowledged Git note."""
        if not isinstance(value, dict) or not isinstance(value.get("text"), str):
            return None
        text = value["text"]
        if (
            value.get("start_char") != 0
            or value.get("end_char") != len(text)
            or value.get("total_chars") != len(text)
        ):
            return None
        checksum = digest(text.encode())
        if value.get("sha256") != checksum or not isinstance(value.get("path"), str):
            return None
        path = Path(value["path"])
        for initialized in self.store.events("memory.initialized"):
            owner = initialized["subject"]
            directory = self.memory.directory(owner)
            if not path.is_relative_to(directory):
                continue
            relative = path.relative_to(directory).as_posix()
            try:
                self.memory.authorize(actor, owner, relative)
            except (PermissionError, ValueError):
                return None
            record = self.states(owner, paths=[relative]).get(relative)
            if not record or not record["source"] or record["source"]["sha256"] != checksum:
                record = None
                for row in reversed(Repository(self.store, owner).versions()):
                    source = row["data"]["files"].get(relative)
                    if source and source["sha256"] == checksum:
                        record = {
                            "owner": owner,
                            "path": relative,
                            "source": source,
                            "revision": "m" + str(row["seq"]),
                            "editor": row["data"].get("editor", owner),
                        }
                        break
            if record:
                item, _ = self.frame(actor, record)
                return item["content"]
        return None
