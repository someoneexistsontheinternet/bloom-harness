"""Owner-approved Markdown revisions; immutable receipts own recovery, Git mirrors writes."""

from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import subprocess

from .agents import Actor, Agents
from .store import atomic, digest, encoded

FIELDS = {
    "path",
    "text",
    "replacements",
    "expected_sha256",
    "review_id",
    "task_status",
    "task_summary",
    "aliases",
}
STATUSES = {"active", "completed", "cancelled", "superseded"}


class MemoryFiles:
    def __init__(self, store):
        self.store, self.agents = store, Agents(store)

    def location(self, actor, path):
        path = Path(path)
        shared = path.parts[:2] == ("shared", "memory")
        if shared and actor != Actor("astra"):
            raise PermissionError("Only the continuous coordinator writes shared memory")
        relative = Path(*path.parts[1:]) if shared else path
        if path.is_absolute() or len(relative.parts) < 2 or relative.parts[0] != "memory":
            raise ValueError("Select an owner memory Markdown file")
        leaf = Path(*relative.parts[1:])
        if any(part in ("..", ".git") for part in leaf.parts) or not (
            leaf.as_posix() in ("L0.md", "L1.md")
            or len(leaf.parts) >= 2
            and leaf.parts[0] in ("entities", "L1", "L2", "L3")
            and leaf.suffix == ".md"
        ):
            raise ValueError("Use L0.md, legacy L1.md, or Markdown under entities/L1/L2/L3")
        owner = "shared" if shared else actor.agent
        directory = (
            self.store.root / "workspace/shared" if shared else self.agents.path(Actor(actor.agent))
        ) / "memory"
        target = (directory / leaf).resolve()
        if not target.is_relative_to(directory.resolve()):
            raise PermissionError("Memory path escapes its owner")
        return owner, directory, leaf, target

    @contextmanager
    def locked(self, owner):
        folder = self.store.control / "memory-locks"
        folder.mkdir(exist_ok=True)
        with (folder / (owner + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def accepted(self, owner):
        key = ("memory-files", owner)
        offset, files = self.store.projections.get(key, (0, {}))
        for row in self.store.events("memory.accepted", owner, after=offset):
            files[row["data"]["path"]] = row
            offset = row["seq"]
        self.store.projections[key] = (offset, files)
        return dict(files)

    @staticmethod
    def heading(text, fallback):
        return next((line.lstrip("# ") for line in text.splitlines() if line.strip()), fallback)

    def task(self, owner, path):
        return next((r for r in self.store.task_rows(owner) if r["path"] == path), None)

    def task_data(self, actor, job, args, source, previous):
        path = args["path"]
        if not path.startswith("memory/L1/"):
            return None
        old = self.task(actor.agent, path)
        turn = self.store.latest("turn.state", job["turn"])
        origin = turn["data"].get("origin") if turn else None
        task_id = old["task_id"] if old else origin or Path(path).stem
        indexed = next(
            (r for r in self.store.task_rows(actor.agent) if r["task_id"] == task_id), {}
        )
        if not old and indexed.get("path") and indexed["path"] != path:
            raise ValueError("This task already uses " + indexed["path"])
        status = args.get("task_status") or indexed.get("status", "active")
        if status not in STATUSES:
            raise ValueError("Unknown task status")
        if (
            status in {"completed", "cancelled", "superseded"}
            and status != indexed.get("status")
            and not args.get("review_id")
        ):
            raise ValueError("Propose the task transition with review_task before applying it")
        body = self.store.read(source).decode()
        return {
            "task_id": task_id,
            "owner": actor.agent,
            "path": path,
            "status": status,
            "original_prompts": indexed.get("original_prompts", []),
            "summary": args.get("task_summary")
            if args.get("task_summary") is not None
            else self.heading(body, task_id),
            "checkpoint_turn": job["turn"],
            "original_checkpoint": indexed.get("original_checkpoint") or job["turn"],
            "review_id": args.get("review_id"),
            "previous": previous,
        }

    def write(self, actor, job, arguments):
        if arguments.get("path", "").startswith("memory/L1/board/"):
            raise ValueError(
                "Investigation cards are maintained with create_task/update_task; use ordinary files for working notes"
            )
        if actor.branch or self.agents.get(actor)["role"] not in ("astra", "sol"):
            raise PermissionError("Only a persistent owner may publish memory")
        if (
            job["name"] != "edit_file"
            or job.get("parent")
            or not set(arguments) <= FIELDS
            or any(value != job["arguments"].get(key) for key, value in arguments.items())
        ):
            raise PermissionError(
                "Memory approval must match the owner's exact declared edit arguments"
            )
        if "path" not in arguments or (arguments.get("text") is None) == (
            arguments.get("replacements") is None
        ):
            raise ValueError("Supply full text or exact replacements")
        owner, directory, leaf, target = self.location(actor, arguments["path"])
        key = "memory-edit:" + job["id"]
        with self.locked(owner):
            old = self.store.by_key(key)
            if old:
                if old["data"].get("arguments_sha256") not in (None, digest(encoded(arguments))):
                    raise ValueError("Memory edit identity changed")
                record = old
            else:
                original = target.read_bytes() if target.exists() else None
                current = digest(original) if original is not None else None
                expected = arguments.get("expected_sha256")
                if expected is None and arguments.get("review_id"):
                    from .task_reviews import TaskReviews

                    review = TaskReviews(self.store).resolve(arguments["review_id"])
                    if not review or review["data"]["owner"] != actor.agent:
                        raise PermissionError("Review is outside this memory owner")
                    expected = review["data"]["base_source"]["sha256"]
                changes = arguments.get("replacements")
                if (changes is None or expected is not None) and current != expected:
                    raise ValueError("Memory revision changed")
                text = arguments.get("text")
                if changes is not None:
                    if not changes or original is None:
                        raise ValueError("Replacements require an existing memory file")
                    text = original.decode()
                    for change in changes:
                        if (
                            not isinstance(change, dict)
                            or set(change) != {"old", "new"}
                            or not isinstance(change["old"], str)
                            or not change["old"]
                            or not isinstance(change["new"], str)
                            or text.count(change["old"]) != 1
                        ):
                            raise ValueError(
                                "Each exact old string must occur once in current memory"
                            )
                        text = text.replace(change["old"], change["new"], 1)
                if not isinstance(text, str):
                    raise ValueError("Memory is Markdown text")
                if arguments.get("review_id"):
                    from .task_reviews import TaskReviews

                    TaskReviews(self.store).authorize(
                        actor,
                        arguments["review_id"],
                        arguments["path"],
                        current,
                        text,
                        arguments.get("task_status"),
                        arguments.get("task_summary"),
                    )
                source = self.store.put(text, "text/markdown")
                task = self.task_data(actor, job, arguments, source, current)
                record = self.store.event(
                    "memory.accepted",
                    owner,
                    {
                        "path": arguments["path"],
                        "source": source,
                        "previous": current,
                        "approval_turn": job["turn"],
                        "approval_job": job["id"],
                        "editor": actor.scope,
                        "arguments_sha256": digest(encoded(arguments)),
                        **({"task": task} if task else {}),
                        **(
                            {"aliases": arguments["aliases"]}
                            if arguments.get("aliases") is not None
                            else {}
                        ),
                    },
                    key=key,
                )
            # A repeated old operation cannot overwrite a newer accepted revision.
            latest = self.accepted(owner)[arguments["path"]]
            atomic(target, self.store.read(latest["data"]["source"]))
            mirror = self.mirror(owner, directory)
        task = (
            {**record["data"]["task"], "revision": "v" + str(record["seq"])}
            if record["data"].get("task")
            else None
        )
        return {
            "path": arguments["path"],
            "sha256": record["data"]["source"]["sha256"],
            "approval": record["key"],
            "checkpoint_turn": record["data"]["approval_turn"],
            "git": mirror,
            **({"task": task} if task else {}),
        }

    def recover(self, owner):
        actor = Actor("astra" if owner == "shared" else owner)
        with self.locked(owner):
            self.store.sync()
            for path, row in self.accepted(owner).items():
                _, _, _, target = self.location(actor, path)
                raw = self.store.read(row["data"]["source"])
                if not target.exists() or target.read_bytes() != raw:
                    atomic(target, raw)

    def mirror(self, owner, directory):
        accepted = self.accepted(owner)
        through = max((r["seq"] for r in accepted.values()), default=0)
        key = "memory-git:" + owner + ":" + str(through)
        old = self.store.by_key(key)
        if old:
            return old["data"]["commit"]
        self.store.event("memory.git_started", owner, {"through": through}, key=key + ":started")
        command = [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "user.name=Bloom",
            "-c",
            "user.email=bloom@localhost",
            "-C",
            str(directory),
        ]

        def run(*args, check=True):
            result = subprocess.run([*command, *args], capture_output=True, text=True)
            if check and result.returncode:
                raise RuntimeError("Private memory Git operation failed: " + args[0])
            return result

        try:
            if not (directory / ".git").exists():
                run("init", "--quiet", "--template=")
            title = "Accepted memory through " + str(through)
            head = run("log", "-1", "--format=%s", check=False)
            if head.returncode or head.stdout.strip() != title:
                paths = []
                for path in accepted:
                    _, _, leaf, _ = self.location(
                        Actor("astra" if owner == "shared" else owner), path
                    )
                    paths.append(str(leaf))
                if paths:
                    run("add", "--", *paths)
                run("commit", "--quiet", "--allow-empty", "-m", title)
            commit = run("rev-parse", "HEAD").stdout.strip()
            self.store.event(
                "memory.git_mirrored", owner, {"through": through, "commit": commit}, key=key
            )
            return commit
        except (OSError, RuntimeError) as exc:
            if not self.store.by_key(key + ":failed"):
                self.store.event(
                    "memory.git_failed",
                    owner,
                    {"through": through, "error": str(exc)},
                    key=key + ":failed",
                )
            return "deferred; accepted originals remain authoritative"

    def catalog(self, owner):
        actor = Actor("astra" if owner == "shared" else owner)
        directory = (
            self.store.root / "workspace/shared" if owner == "shared" else self.agents.path(actor)
        ) / "memory"
        self.recover(owner)
        accepted = self.accepted(owner)
        records = []
        paths = [p for p in (directory / "L0.md", directory / "L1.md") if p.exists()]
        for folder in ("entities", "L1", "L2", "L3"):
            paths.extend((directory / folder).rglob("*.md"))
        for path in sorted(paths):
            relative = path.relative_to(directory)
            if ".git" in relative.parts:
                continue
            logical = ("shared/memory/" if owner == "shared" else "memory/") + str(relative)
            try:
                self.location(actor, logical)
            except (ValueError, PermissionError):
                continue
            row = accepted.get(logical)
            text = self.store.read(row["data"]["source"]).decode() if row else path.read_text()
            source = row["data"]["source"] if row else self.store.put(text, "text/markdown")
            records.append(
                {
                    "owner": owner,
                    "path": logical,
                    "relative": str(relative),
                    "title": self.heading(text, str(relative)),
                    "text": text,
                    "source": source,
                    "seq": row["seq"] if row else 0,
                    "revision": str(row["seq"]) if row else source["sha256"][:12],
                }
            )
        return records
