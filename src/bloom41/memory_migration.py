"""Copy-first operator migration and inspection; no inference or source-history rewrite."""

from contextlib import contextmanager
import fcntl
from pathlib import Path

from .agents import Actor, Agents, resource_directory
from .memory import INITIAL, Memory, Repository, note_path
from .memory_guidance import role_text
from .store import atomic, digest, encoded, identifier, uid


class MemoryMigration:
    def __init__(self, store):
        self.store, self.memory, self.agents = store, Memory(store), Agents(store)

    @contextmanager
    def idle(self):
        with (self.store.control / "runtime.lock").open("a+") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Stop the workspace runner before memory migration") from None
            for kind, terminal in (
                ("turn.state", {"completed", "abandoned", "superseded"}),
                ("job.state", {"completed", "failed", "cancelled"}),
            ):
                latest = {row["subject"]: row["data"] for row in self.store.events(kind)}
                if any(value["status"] not in terminal for value in latest.values()):
                    raise RuntimeError("Settle pending or uncertain turns/jobs before migration")
            yield

    def prepare(self):
        with self.idle():
            if (
                self.store.by_key("memory-migration-activated")
                or (self.store.by_key("memory-format") or {}).get("data", {}).get("format")
                == "semantic"
            ):
                raise ValueError("This workspace already uses semantic memory")
            if self.store.by_key("memory-migration-activating"):
                raise ValueError("Finish the prepared activation first")
            ident = uid("migration")
            owners = [
                value["id"] for value in self.agents.all() if value["role"] in ("astra", "sol")
            ]
            if not owners:
                raise ValueError("Initialize a legacy workspace before migration")
            manifest = {"id": ident, "owners": {}, "contracts": {}}
            folder = self.store.control / "memory-migrations" / ident
            for owner in [*owners, "shared"]:
                directory = self.memory.directory(owner)
                originals, accepted = {}, {}
                for row in self.store.events("memory.accepted", owner):
                    path = Path(row["data"]["path"])
                    path = Path(*path.parts[2:]) if owner == "shared" else Path(*path.parts[1:])
                    accepted[path.as_posix()] = row["data"]["source"]
                for path in sorted(directory.rglob("*.md")):
                    relative = path.relative_to(directory)
                    if path.is_symlink() or any(
                        p.is_symlink() for p in path.parents if p != directory.parent
                    ):
                        raise PermissionError("Legacy memory must be ordinary owned files")
                    originals[relative.as_posix()] = self.store.put(
                        path.read_bytes(), "text/markdown"
                    )
                source = {**originals, **accepted}
                files = {
                    name: text
                    for name, text in INITIAL.items()
                    if name not in source or self.store.read(source[name]).decode() == text
                }
                mapping = []
                for name, ref in source.items():
                    destination = (
                        "L0.md"
                        if name == "L0.md"
                        else "L1/legacy.md"
                        if name == "L1.md"
                        else "L3/legacy/" + name
                    )
                    note_path(destination)
                    text = self.store.read(ref).decode()
                    files[destination] = text
                    mapping.append(
                        {
                            "original": name,
                            "destination": destination,
                            "source": ref,
                            "classification": "original L0"
                            if name == "L0.md"
                            else "preserved active commitments"
                            if name == "L1.md"
                            else "unclassified legacy history",
                        }
                    )
                    for kind, value in (("accepted", ref), ("originals", originals.get(name))):
                        if value:
                            target = folder / kind / owner / name
                            atomic(target, self.store.read(value))
                            if digest(target.read_bytes()) != value["sha256"]:
                                raise OSError("Legacy memory copy verification failed")
                files["L3/legacy/migration-map.md"] = (
                    "# Preserved legacy memory\n\nOld L2 content remains unclassified history, not a newly endorsed lesson.\n\n"
                    + "\n".join(
                        "- "
                        + item["original"]
                        + " → "
                        + item["destination"]
                        + " ("
                        + item["classification"]
                        + ")"
                        for item in mapping
                    )
                    + "\n"
                )
                manifest["owners"][owner] = {
                    "originals": originals,
                    "files": {
                        name: self.store.put(text, "text/markdown") for name, text in files.items()
                    },
                    "mapping": mapping,
                }
            for agent in self.agents.all():
                path = self.agents.path(agent["id"]) / "instructions.md"
                text = path.read_text()
                manifest["contracts"][agent["id"]] = {
                    "original": self.store.put(text, "text/markdown"),
                    "replacement": self.store.put(
                        role_text(text, agent["role"], True), "text/markdown"
                    ),
                }
            atomic(folder / "manifest.json", encoded(manifest))
            self.store.event(
                "memory.migration_prepared",
                ident,
                {"manifest": self.store.put(manifest), "directory": str(folder)},
                key="memory-migration:" + ident,
            )
            return {
                "id": ident,
                "status": "prepared",
                "manifest": str(folder / "manifest.json"),
                "owners": list(manifest["owners"]),
                "model_calls": 0,
            }

    def activate(self, ident):
        identifier(ident)
        with self.idle():
            row = self.store.by_key("memory-migration:" + ident)
            if not row:
                raise ValueError("Unknown prepared memory migration")
            completed = self.store.by_key("memory-migration-activated")
            if completed:
                if completed["subject"] != ident:
                    raise ValueError("A different migration is already activated")
                return completed["data"]
            other = self.store.by_key("memory-migration-activating")
            if other and other["subject"] != ident:
                raise ValueError("A different migration activation is already accepted")
            manifest = self.store.json(row["data"]["manifest"])
            for owner, data in manifest["owners"].items():
                directory = self.memory.directory(owner)
                allowed = set(data["originals"]) | (set(data["files"]) if other else set())
                if any(
                    path.relative_to(directory).as_posix() not in allowed
                    for path in directory.rglob("*.md")
                ):
                    raise ValueError("Legacy memory gained files after preparation: " + owner)
                for path, ref in data["originals"].items():
                    current = directory / path
                    permitted = {ref["sha256"]}
                    if other and path in data["files"]:
                        permitted.add(data["files"][path]["sha256"])
                    if (
                        not current.is_file()
                        or current.is_symlink()
                        or digest(current.read_bytes()) not in permitted
                    ):
                        raise ValueError(
                            "Legacy memory changed after preparation: " + owner + "/" + path
                        )
                for path, ref in data["files"].items():
                    current = directory / path
                    if current.exists() and (
                        current.is_symlink() or digest(current.read_bytes()) != ref["sha256"]
                    ):
                        raise ValueError(
                            "New memory destination conflicts with an existing file: "
                            + owner
                            + "/"
                            + path
                        )
            for owner, data in manifest["contracts"].items():
                path = self.agents.path(owner) / "instructions.md"
                if digest(path.read_bytes()) not in {
                    data["original"]["sha256"],
                    data["replacement"]["sha256"],
                }:
                    raise ValueError("Role contract changed after preparation: " + owner)
            scopes = [Actor(value["id"]) for value in self.agents.all()]
            scopes += [
                Actor(value["data"]["owner"], value["subject"])
                for value in self.store.events("branch.created")
            ]
            installs = []
            for actor in scopes:
                role = self.agents.get(actor)["role"]
                for tool in (
                    ("memory", "memory_recall")
                    if role in ("astra", "sol")
                    else ("memory",)
                    if role == "terra"
                    else ()
                ):
                    path = self.agents.path(actor) / "tools" / (tool + ".py")
                    source = (resource_directory("bundled") / (tool + ".py")).read_bytes()
                    if path.exists() and path.read_bytes() != source:
                        raise ValueError(
                            "Existing custom memory tool needs explicit reconciliation: "
                            + actor.scope
                        )
                    installs.append((path, source))
            self.store.event(
                "memory.migration_activating",
                ident,
                {"manifest": row["data"]["manifest"]},
                key="memory-migration-activating",
            )
            for owner, data in manifest["owners"].items():
                Repository(self.store, owner).initialize(
                    {name: self.store.read(ref).decode() for name, ref in data["files"].items()}
                )
                self.memory.materialize(owner)
            for owner, data in manifest["contracts"].items():
                atomic(
                    self.agents.path(owner) / "instructions.md",
                    self.store.read(data["replacement"]),
                )
            for path, source in installs:
                atomic(path, source)
            result = {
                "id": ident,
                "format": "semantic",
                "manifest": row["data"]["manifest"],
                "model_calls": 0,
            }
            self.store.event(
                "memory.migration_activated",
                ident,
                result,
                key="memory-migration-activated",
            )
            return result


def inspect(store):
    from .context import Context

    initialized = store.events("memory.initialized")
    result = {
        "format": "semantic"
        if store.by_key("memory-migration-activated")
        else (store.by_key("memory-format") or {}).get("data", {}).get("format", "legacy"),
        "owners": [],
        "publications": [],
        "completed_input_views": [],
        "pending_migration": None,
    }
    active = store.by_key("memory-migration-activating")
    if active and not store.by_key("memory-migration-activated"):
        result["pending_migration"] = active["subject"]
    for row in initialized:
        repo = Repository(store, row["subject"])
        result["owners"].append(
            {"owner": row["subject"], **repo.version(), "notes": len(repo.paths())}
        )
    for row in store.events("memory.published"):
        result["publications"].append(
            {
                "owner": row["subject"],
                "revision": "m" + str(row["seq"]),
                "editor": row["data"]["editor"],
                "files": list(row["data"]["files"]),
                "task": row["data"].get("task"),
            }
        )
    context = Context(store)
    for row in store.events("model.completed"):
        started = store.by_key("model-started:" + row["data"]["id"])
        if not started:
            continue
        view = context.request_view(started["data"]["request"])
        if view.get("memory"):
            result["completed_input_views"].append(
                {"call": row["data"]["id"], "actor": row["subject"], "memory": view["memory"]}
            )
    return result
