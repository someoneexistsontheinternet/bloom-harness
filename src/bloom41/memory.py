"""Semantic Markdown memory and its private Git version store; DRAM stays separate."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path, PurePosixPath
import subprocess
import uuid
import yaml

from .agents import Actor, Agents
from .store import atomic, digest, identifier
from .tasks import Tasks


LAYERS = {
    "L0": "Self and personality, maintained by the persistent owner.",
    "L1": "Current tasks, assumptions, findings and unfinished commitments.",
    "L2": "Recent events and reusable lessons, with scope and qualifications.",
    "L3": "Detailed project episodes linked to exact DRAM evidence.",
}
INITIAL = {
    "index.md": "# Semantic memory\n\n"
    + "\n".join(f"- {name}: {meaning}" for name, meaning in LAYERS.items())
    + "\n\nDRAM contains exact native history, tool results and evidence outside this repository.\n",
    "L0.md": "",
    "L1/index.md": "# Current work\n",
    "L2/recent.md": "# Recent events\n",
    "L2/lessons/index.md": "# Reusable lessons\n",
    "L3/index.md": "# Project history\n",
}


def note_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError("Memory needs a relative Markdown path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part.startswith(".") for part in path.parts)
        or path.suffix != ".md"
        or not (
            value in ("index.md", "L0.md", "L1.md")
            or (len(path.parts) > 1 and path.parts[0] in ("L1", "L2", "L3"))
        )
    ):
        raise ValueError("Select L0.md or a Markdown note under L1, L2 or L3")
    return value


class Repository:
    """Git objects are outside all tool read roots; only scoped notes are projected."""

    ref = "refs/heads/memory"

    def __init__(self, store, owner):
        self.store = store
        self.owner = identifier(owner)
        self.root = store.control / "memory" / self.owner
        self.git_dir = self.root / "repository.git"

    @contextmanager
    def locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "writer.lock").open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield

    def git(self, *arguments, data=None, env=None, check=True):
        environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        environment.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0",
        )
        environment.update(env or {})
        result = subprocess.run(
            [
                "git",
                "--git-dir=" + str(self.git_dir),
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "core.fsync=all",
                *arguments,
            ],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
        )
        if check and result.returncode:
            raise RuntimeError("Memory Git operation failed: " + result.stderr.decode().strip())
        return result.stdout if check else result

    def head(self):
        result = self.git("rev-parse", "--verify", self.ref, check=False)
        if result.returncode:
            return None
        return result.stdout.decode().strip()

    def build(self, parent, changes, *, editor, stamp, operation):
        """Create a deterministic commit without moving its publication reference."""
        identifier(editor)
        index = self.root / ("index-" + uuid.uuid4().hex)
        environment = {
            "GIT_INDEX_FILE": str(index),
            "GIT_AUTHOR_NAME": editor,
            "GIT_AUTHOR_EMAIL": editor + "@bloom.local",
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_NAME": editor,
            "GIT_COMMITTER_EMAIL": editor + "@bloom.local",
            "GIT_COMMITTER_DATE": stamp,
        }
        try:
            self.git("read-tree", parent or "--empty", env=environment)
            for name, text in sorted(changes.items()):
                note_path(name)
                if text is None:
                    self.git("update-index", "--force-remove", "--", name, env=environment)
                else:
                    if not isinstance(text, str) or "\0" in text:
                        raise ValueError("Semantic memory must be plain text")
                    blob = (
                        self.git("hash-object", "-w", "--stdin", data=text.encode())
                        .decode()
                        .strip()
                    )
                    self.git(
                        "update-index",
                        "--add",
                        "--cacheinfo",
                        "100644",
                        blob,
                        name,
                        env=environment,
                    )
            tree = self.git("write-tree", env=environment).decode().strip()
            return (
                self.git(
                    "commit-tree",
                    tree,
                    *(["-p", parent] if parent else []),
                    data=("Memory " + operation + "\n").encode(),
                    env=environment,
                )
                .decode()
                .strip()
            )
        finally:
            index.unlink(missing_ok=True)

    def initialize(self, files=None):
        files = dict(INITIAL if files is None else files)
        if not files:
            raise ValueError("A memory repository needs its semantic index")
        for path, text in files.items():
            note_path(path)
            if not isinstance(text, str) or "\0" in text:
                raise ValueError("Semantic memory must be plain text")
        with self.locked():
            sources = {path: self.store.put(text, "text/markdown") for path, text in files.items()}
            intent = self.store.event(
                "memory.initializing",
                self.owner,
                {"format": 1, "files": sources},
                key="memory-initializing:" + self.owner,
            )
            accepted = self.store.by_key("memory-initialized:" + self.owner)
            if accepted:
                return accepted
            if not (self.git_dir / "HEAD").exists():
                self.git("init", "--bare", "--initial-branch=memory", str(self.git_dir))
            commit = self.build(
                None, files, editor=self.owner, stamp=intent["at"], operation="initialize"
            )
            current = self.head()
            if current not in (None, commit):
                raise RuntimeError("Memory initialization found an unrelated Git head")
            if current != commit:
                self.git("update-ref", self.ref, commit, "")
            return self.store.event(
                "memory.initialized",
                self.owner,
                {"format": 1, "commit": commit, "files": sources},
                key="memory-initialized:" + self.owner,
            )

    def versions(self):
        rows = [
            *self.store.events("memory.initialized", self.owner),
            *self.store.events("memory.published", self.owner),
        ]
        return sorted(rows, key=lambda row: row["seq"])

    def version(self, value=None):
        rows = self.versions()
        selected = (
            rows[-1]
            if rows and value is None
            else next(
                (row for row in rows if value in ("m" + str(row["seq"]), row["data"]["commit"])),
                None,
            )
        )
        if not selected:
            raise ValueError("Unknown memory revision in this owner scope")
        return {"revision": "m" + str(selected["seq"]), "commit": selected["data"]["commit"]}

    def paths(self, revision=None):
        commit = self.version(revision)["commit"]
        return [
            note_path(name.decode())
            for name in self.git("ls-tree", "-r", "--name-only", "-z", commit).split(b"\0")
            if name
        ]

    def read(self, path, revision=None):
        path = note_path(path)
        version = self.version(revision)
        if path not in self.paths(version["revision"]):
            raise FileNotFoundError(path)
        return {
            **version,
            "path": path,
            "text": self.git("show", version["commit"] + ":" + path).decode(),
        }

    def search(self, query, *, revision=None, prefix="", limit=12):
        if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 50:
            raise ValueError("Supply search text and a limit from 1 to 50")
        result = []
        for path in self.paths(revision):
            if prefix and not path.startswith(prefix):
                continue
            note = self.read(path, revision)
            for number, line in enumerate(note["text"].splitlines(), 1):
                if query.casefold() in line.casefold():
                    result.append(
                        {"path": path, "revision": note["revision"], "line": number, "text": line}
                    )
                    if len(result) == limit:
                        return result
        return result


class Memory:
    def __init__(self, store):
        self.store = store
        self.agents = Agents(store)

    def authorize(self, actor, owner, path, *, write=False):
        """L1 follows task membership; private durable layers keep owner authority."""
        path = note_path(path)
        role = self.agents.get(actor)["role"]
        if role == "terra":
            if write:
                raise PermissionError("Terra observes memory but cannot author it")
            actor = self.agents.monitored(actor)
            role = self.agents.get(actor)["role"]
        if role not in ("astra", "sol"):
            raise PermissionError("Only persistent owners and their investigation team use memory")
        if owner != "shared":
            if self.agents.get(Actor(owner))["role"] not in ("astra", "sol"):
                raise PermissionError("Semantic memory belongs to a persistent owner")
        own = owner == actor.agent or (owner == "shared" and actor == Actor("astra"))
        parts = PurePosixPath(path).parts
        if own and (not write or not actor.branch):
            return
        if not write and owner == "shared":
            return
        if len(parts) > 2 and parts[0] == "L1":
            tasks = Tasks(self.store)
            try:
                member = tasks.member(actor, parts[1])
                owner_member = owner == "shared" or tasks.member(Actor(owner), parts[1])
            except ValueError:
                member = owner_member = False
            if member and owner_member:
                return
        if not write and path != "L0.md":
            rows = [
                row
                for row in self.store.events("memory.access", owner)
                if row["data"]["recipient"] in (actor.scope, actor.agent)
                and row["data"]["path"] == path
            ]
            if rows and rows[-1]["data"]["enabled"]:
                return
        raise PermissionError("This memory layer/task is outside the actor's scope")

    def grant(self, actor, owner, path, recipient, *, enabled, operation):
        path = note_path(path)
        if actor.branch or actor.agent != ("astra" if owner == "shared" else owner):
            raise PermissionError("Only the persistent memory owner changes read sharing")
        self.authorize(actor, owner, path, write=True)
        if path == "L0.md" or type(enabled) is not bool:
            raise ValueError("L0 stays private; read sharing requires a boolean enabled value")
        self.agents.get(Actor(recipient))
        return self.store.event(
            "memory.access",
            owner,
            {"path": path, "recipient": recipient, "enabled": enabled, "editor": actor.scope},
            key="memory-access:" + identifier(operation),
        )

    def legacy(self, actor):
        """Compatibility reader; existing recordings keep their original layer meanings."""
        groups = {}
        for scope, folder in (
            (actor.agent, self.agents.path(Actor(actor.agent)) / "memory"),
            ("shared", self.store.root / "workspace/shared/memory"),
        ):
            accepted = {}
            for row in self.store.events("memory.accepted", scope):
                accepted[row["data"]["path"]] = row
            for row in accepted.values():
                relative = Path(row["data"]["path"])
                relative = (
                    Path(*relative.parts[2:]) if scope == "shared" else Path(*relative.parts[1:])
                )
                destination = folder / relative
                raw = self.store.read(row["data"]["source"])
                if not destination.exists() or destination.read_bytes() != raw:
                    atomic(destination, raw)
            records = {}
            for name in ("L0.md", "L1.md"):
                path = folder / name
                records[name] = path.read_text() if path.exists() else ""
            records["L2_index"] = [
                {
                    "path": ("shared/memory/" if scope == "shared" else "memory/")
                    + str(p.relative_to(folder)),
                    "sha256": digest(p.read_bytes()),
                    "bytes": p.stat().st_size,
                }
                for p in sorted((folder / "L2").glob("*.md"))
            ]
            groups["shared" if scope == "shared" else "private"] = records
        return groups


class Records:
    """Attributed L1 task/claim documents; changing a child never closes its parent."""

    states = {
        "task": ("open", "working", "blocked", "done", "retired"),
        "claim": ("hypothesis", "supported", "contested", "retracted"),
    }
    fields = {
        "kind",
        "title",
        "details",
        "criteria",
        "justification",
        "responsible",
        "status",
        "parent",
        "related",
    }

    def __init__(self, store):
        self.store = store
        self.memory = Memory(store)
        self.tasks = Tasks(store)

    @staticmethod
    def parse(text):
        if not isinstance(text, str) or not text.startswith("---\n"):
            raise ValueError("Expected an attributed L1 record")
        try:
            header, body = text[4:].split("\n---\n", 1)
            metadata = yaml.safe_load(header)
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError("Invalid L1 record") from exc
        if not isinstance(metadata, dict) or metadata.get("kind") not in Records.states:
            raise ValueError("Invalid L1 record kind")
        return metadata, body

    def prepare(self, actor, owner, task, change, *, operation, previous=None):
        """Prepare exact Markdown; the publication boundary commits it atomically later."""
        task = self.tasks.get(task)["id"]
        if not isinstance(change, dict) or set(change) - self.fields:
            raise ValueError("Record edits accept content/status, not author or revision fields")
        old, _ = self.parse(previous["text"]) if previous else ({}, "")
        if old and old.get("task") != task:
            raise ValueError("A record cannot silently move between tasks")
        kind = change.get("kind", old.get("kind", "task"))
        if kind not in self.states or (old and kind != old["kind"]):
            raise ValueError("Choose task or claim; an existing kind is stable")
        folder = "tasks" if kind == "task" else "claims"
        self.memory.authorize(actor, owner, f"L1/{task}/{folder}/record.md", write=True)
        required = "criteria" if kind == "task" else "justification"
        content = {}
        # Read the exact prepared fields instead of reparsing arbitrary Markdown
        # headings inside details/criteria. The Git text must match that receipt.
        if old:
            receipt = next(
                (
                    row
                    for row in self.store.events("memory.record_prepared", old.get("edited_by"))
                    if "e" + str(row["seq"]) == old.get("edit")
                ),
                None,
            )
            if not receipt:
                raise ValueError("The record's attributed edit receipt is missing")
            content = dict(receipt["data"]["content"])
            rendered = self.store.by_key("memory-record-rendered:" + str(receipt["seq"]))
            if (
                not rendered
                or self.store.read(rendered["data"]["source"]).decode() != previous["text"]
            ):
                raise ValueError("Record text differs from its attributed edit")
        for key in ("title", "details", "criteria", "justification"):
            if key in change:
                if not isinstance(change[key], str):
                    raise ValueError("Record content must be Markdown text")
                content[key] = change[key]
        for key in ("title", "details", required):
            if not content.get(key, "").strip():
                raise ValueError("A " + kind + " needs " + key)
        responsible = change.get(
            "responsible", old.get("responsible", actor.agent if owner == "shared" else owner)
        )
        branch = self.store.latest("branch.created", responsible)
        person = Actor(branch["data"]["owner"], responsible) if branch else Actor(responsible)
        self.memory.agents.get(person)
        if not self.tasks.member(person, task) and person.agent != owner:
            raise PermissionError("Responsibility must identify an assigned agent")
        status = change.get("status", old.get("status", self.states[kind][0]))
        if status not in self.states[kind]:
            raise ValueError("Unknown " + kind + " status")
        links = {key: change.get(key, old.get(key)) for key in ("parent", "related")}
        if links["parent"] is not None:
            identifier(links["parent"])
        if links["related"] is not None:
            if not isinstance(links["related"], list):
                raise ValueError("Related items must be a list of IDs")
            for item in links["related"]:
                identifier(item)
        event = self.store.event(
            "memory.record_prepared",
            actor.scope,
            {
                "owner": owner,
                "task": task,
                "change": change,
                "content": content,
                "previous": previous["revision"] if previous else None,
                "path": previous["path"] if previous else None,
            },
            key="memory-record:" + identifier(operation),
        )
        ident = old.get("id") or ("w" if kind == "task" else "c") + str(event["seq"])
        path = f"L1/{task}/{folder}/{ident}.md"
        if previous and previous["path"] != path:
            raise ValueError("Record identity differs from its path")
        if ident == links["parent"]:
            raise ValueError("A task cannot be its own parent")
        metadata = {
            "id": ident,
            "kind": kind,
            "task": task,
            "status": status,
            "responsible": responsible,
            "created_by": old.get("created_by", actor.scope),
            "edited_by": actor.scope,
            "created": old.get("created", event["at"]),
            "updated": event["at"],
            "edit": "e" + str(event["seq"]),
            **({"previous": previous["revision"]} if previous else {}),
            **{key: value for key, value in links.items() if value is not None},
        }
        text = self.render(metadata, content)
        self.store.event(
            "memory.record_rendered",
            actor.scope,
            {"prepared": event["key"], "source": self.store.put(text, "text/markdown")},
            key="memory-record-rendered:" + str(event["seq"]),
        )
        return {
            "path": path,
            "text": text,
            "id": ident,
            "prepared": event["key"],
        }

    @staticmethod
    def render(metadata, content):
        body = "# " + content["title"]
        for key, heading in (
            ("details", "Details"),
            ("criteria", "Completion criteria"),
            ("justification", "Justification"),
        ):
            if key in content:
                body += "\n\n## " + heading + "\n\n" + content[key]
        return (
            "---\n"
            + yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True)
            + "---\n"
            + body
            + "\n"
        )
