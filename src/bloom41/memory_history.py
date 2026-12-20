"""Owner-authored semantic closeout; history publication never closes the agent."""

from pathlib import PurePosixPath
import re

from .agents import Actor
from .memory import Memory, Records, Repository, note_path
from .store import identifier
from .tasks import Tasks


class MemoryHistory:
    def __init__(self, store):
        self.store = store
        self.memory = Memory(store)

    @staticmethod
    def compaction_payload(text, task):
        """Optional authored sections; malformed structure retains the complete memo."""
        text = text.strip()
        headings = list(
            re.finditer(r"^## (Working memo|Recent event|Reusable lessons)\s*$", text, re.M)
        )
        expected = ["Working memo", "Recent event", "Reusable lessons"]
        if [match[1] for match in headings] == expected and headings[0].start() == 0:
            sections = {
                match[1]: text[
                    match.end() : headings[index + 1].start()
                    if index + 1 < len(headings)
                    else len(text)
                ].strip()
                for index, match in enumerate(headings)
            }
            if sections["Working memo"]:
                lesson = sections["Reusable lessons"]
                lessons = (
                    []
                    if lesson.lower().strip(". ")
                    in (
                        "",
                        "none",
                        "no reusable lessons",
                        "nothing reusable",
                        "no new lessons",
                        "n/a",
                    )
                    else [
                        {
                            "title": "Lessons from this working-context handoff",
                            "scope": "As qualified by the owner below; source task "
                            + (task or "continuity"),
                            "text": lesson,
                        }
                    ]
                )
                return sections["Working memo"], {
                    "episode": sections["Working memo"],
                    "event": sections["Recent event"]
                    or "Prepared a working-context handoff for " + (task or "continuity"),
                    "lessons": lessons,
                }
        return text, {
            "episode": text,
            "event": "Prepared a working-context handoff for " + (task or "continuity"),
        }

    def closeout(self, actor, owner, expected, task, payload, *, operation, turn=None):
        if actor.branch or actor.agent != ("astra" if owner == "shared" else owner):
            raise PermissionError("Only the persistent owner publishes its semantic history")
        self.memory.authorize(actor, owner, "L3/index.md", write=True)
        if not isinstance(payload, dict) or set(payload) - {
            "episode",
            "event",
            "lessons",
            "completed",
            "references",
        }:
            raise ValueError(
                "Closeout accepts episode, event, optional lessons/completed/references"
            )
        for field in ("episode", "event"):
            if not isinstance(payload.get(field), str) or not payload[field].strip():
                raise ValueError("Closeout needs an authored " + field)
        lessons, completed, references = (
            payload.get(field, []) for field in ("lessons", "completed", "references")
        )
        if any(not isinstance(value, list) for value in (lessons, completed, references)):
            raise ValueError("Closeout lessons, completed tasks and references are lists")
        if any(not isinstance(ref, str) for ref in references):
            raise ValueError("Keep exact references as text, not copied raw payloads")
        task_data = Tasks(self.store).get(task) if task else None
        task = task_data["id"] if task_data else None
        request = {
            "owner": owner,
            "editor": actor.scope,
            "expected": expected,
            "task": task,
            "payload": payload,
            "operation": identifier(operation),
            "turn": turn,
        }
        plan = self.store.event(
            "memory.closeout_prepared", owner, request, key="memory-closeout:" + operation
        )
        old = self.store.by_key("memory-closed-out:" + operation)
        if old:
            return old["data"]
        prepared = self.store.by_key("memory-closeout-changes:" + operation)
        if not prepared:
            repo = Repository(self.store, owner)
            repo.version(expected)
            episode_path = f"L3/{task or 'continuity'}/episode-{plan['seq']}.md"
            event_path = f"L2/events/event-{plan['seq']}.md"
            scope = "Task: " + (task or "continuity") + "\nRecorded: " + plan["at"]
            origin = ("\nOriginal instruction: " + task_data["origin"]) if task_data else ""
            links = "\n".join("- " + value for value in references)
            episode = (
                f"# Episode {plan['seq']}\n\n"
                + scope
                + origin
                + "\n\n"
                + payload["episode"]
                + ("\n\n## Exact records\n\n" + links if links else "")
                + "\n"
            )
            event = (
                "# "
                + payload["event"]
                + "\n\n"
                + scope
                + "\n\nDetailed history: "
                + episode_path
                + "\n"
            )
            changes = [{"path": episode_path, "text": episode}, {"path": event_path, "text": event}]
            lesson_paths = []
            for number, lesson in enumerate(lessons, 1):
                if (
                    not isinstance(lesson, dict)
                    or set(lesson) - {"path", "title", "scope", "text"}
                    or any(
                        not isinstance(lesson.get(field), str) or not lesson[field].strip()
                        for field in ("title", "scope", "text")
                    )
                ):
                    raise ValueError(
                        "A lesson needs a title, applicability scope and authored text"
                    )
                path = note_path(
                    lesson.get("path") or f"L2/lessons/lesson-{plan['seq']}-{number}.md"
                )
                if not path.startswith("L2/lessons/"):
                    raise ValueError("Reusable lessons belong under L2/lessons")
                lesson_paths.append(path)
                changes.append(
                    {
                        "path": path,
                        "text": "# "
                        + lesson["title"]
                        + "\n\nApplies to: "
                        + lesson["scope"]
                        + "\n\n"
                        + lesson["text"]
                        + "\n\nSupporting episode: "
                        + episode_path
                        + "\n",
                    }
                )
            for path in completed:
                note_path(path)
                parts = PurePosixPath(path).parts
                note = repo.read(path, expected)
                metadata, _ = Records(self.store).values(note)
                if (
                    len(parts) != 4
                    or parts[:3] != ("L1", task, "tasks")
                    or metadata["kind"] != "task"
                    or metadata["task"] != task
                ):
                    raise ValueError(
                        "Retire only explicitly selected task records; preserve claims and other tasks"
                    )
                changes.append(
                    {
                        "path": path,
                        "record": {
                            "status": "retired",
                            "details": "Completed work archived in "
                            + episode_path
                            + ". Original task detail remains at "
                            + path
                            + " @ "
                            + expected
                            + ". Its completion criteria remain below.",
                        },
                    }
                )
            prepared = self.store.event(
                "memory.closeout_changes",
                owner,
                {
                    "changes": self.store.put(changes),
                    "episode": episode_path,
                    "event": event_path,
                    "lessons": lesson_paths,
                    "retired": completed,
                },
                key="memory-closeout-changes:" + operation,
            )
        publication = self.memory.publish(
            actor,
            owner,
            expected,
            self.store.json(prepared["data"]["changes"]),
            operation=operation,
            turn=turn,
            task=task,
        )
        result = {
            **publication,
            **{key: prepared["data"][key] for key in ("episode", "event", "lessons", "retired")},
        }
        self.store.event("memory.closed_out", owner, result, key="memory-closed-out:" + operation)
        return result

    def recover(self, owner):
        """Finish only already accepted Git publication acknowledgments, without inference."""
        for plan in self.store.events("memory.closeout_prepared", owner):
            request = plan["data"]
            if not self.store.by_key(
                "memory-closed-out:" + request["operation"]
            ) and self.store.by_key("memory-publish-intent:" + request["operation"]):
                self.closeout(
                    Actor(request["editor"]),
                    owner,
                    request["expected"],
                    request["task"],
                    request["payload"],
                    operation=request["operation"],
                    turn=request["turn"],
                )
