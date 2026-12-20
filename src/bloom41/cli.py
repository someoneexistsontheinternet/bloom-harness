"""CLI gateway; installation/import never starts inference or browser automation."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

from .agents import Agents
from .loop import Loop
from .evidence_view import configure
from .messages import Messages
from .models import Responses
from .store import Store, uid
from .tasks import Tasks
from .memory import configure as configure_memory


def summary(store):
    turns, jobs = {}, {}
    for kind, destination in (("turn.state", turns), ("job.state", jobs)):
        for row in store.events(kind):
            destination[row["subject"]] = {
                k: row["data"].get(k) for k in ("id", "scope", "agent", "name", "status", "error")
            }
    return {
        "agents": Agents(store).all(),
        "turns": list(turns.values()),
        "jobs": list(jobs.values()),
        "requests": len(store.events("model.started")),
        "responses": len(store.events("model.completed")),
        "failures": len(store.events("model.failed")),
    }


async def readline():
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def ready():
        if not future.done():
            future.set_result(sys.stdin.readline())

    loop.add_reader(sys.stdin.fileno(), ready)
    try:
        return await future
    finally:
        loop.remove_reader(sys.stdin.fileno())


def browser_service(args, store):
    from bloom_safari.pages import DEFAULT_WINDOWS
    from bloom_safari.service import BrowserService
    from bloom_safari.tab_service import TabBrowserService
    from bloom_safari.tabs import DEFAULT_CAPTURE_WINDOWS

    options = {
        "browser_workspace": (args.browser_root / "workspace") if args.browser_root else None
    }
    if args.browser_mode == "tabs":
        return TabBrowserService(
            store,
            **options,
            window_limit=args.browser_windows or DEFAULT_CAPTURE_WINDOWS,
            tab_limit=args.browser_tabs,
        )
    return BrowserService(store, **options, window_limit=args.browser_windows or DEFAULT_WINDOWS)


async def execute(args):
    if args.command == "demo":
        from .demo import DemoProvider

        with_store = Store(args.root)
        occupied = bool(with_store.events())
        with_store.close()
        if occupied:
            raise ValueError("Use a fresh --root for the explicitly scripted demo")
        provider = DemoProvider()
    else:
        provider = Responses(
            args.provider, timeout=args.idle_timeout, deadline=args.request_deadline
        )
    loop = Loop(
        args.root,
        provider,
        heartbeat=0.01 if args.command == "demo" else args.heartbeat,
        trusted_tools=args.trusted_tools,
        output=lambda text: print(text, flush=True),
        evidence_view=args.evidence_view,
        memory_format=args.memory_format,
    )
    browser = browser_service(args, loop.store)
    loop.services["safari"] = browser
    try:
        if args.command == "demo":
            loop.models.grant(40)
            loop.messages.deliver(
                "user",
                "astra",
                "Use a specialist to calculate 2+2 and check the evidence.",
                message_id="demo-question",
            )
            await loop.run(seconds=30)
            answers = loop.messages.pending("user")
            if (
                len(answers) != 1
                or "result is 4" not in loop.store.read(answers[0]["body"]).decode()
            ):
                raise RuntimeError(
                    "Demo did not produce its checked final answer: " + json.dumps(loop.status())
                )
            calls = len(provider.requests)
            await loop.run(seconds=0.1)
            if len(provider.requests) != calls:
                raise AssertionError("Idle demo unexpectedly bought another model request")
            print(
                json.dumps(
                    {
                        "simulated_models": True,
                        "external_model_requests": 0,
                        "scripted_requests": calls,
                        "verified_user_messages": len(answers),
                        "workspace": str(loop.store.root),
                    }
                )
            )
        elif args.command == "resume":
            print(json.dumps(loop.resume(loop.messages.resolve(args.actor), args.reason)))
        elif args.command == "chat":
            runner = asyncio.create_task(loop.run(watch=True, seconds=args.seconds))
            try:
                while not runner.done():
                    print("bloom> ", end="", flush=True)
                    pending_input = asyncio.create_task(readline())
                    done, _ = await asyncio.wait(
                        [pending_input, runner], return_when=asyncio.FIRST_COMPLETED
                    )
                    if runner in done:
                        pending_input.cancel()
                        await asyncio.gather(pending_input, return_exceptions=True)
                        break
                    line = pending_input.result().strip()
                    if line in ("/quit", ""):
                        break
                    if line == "/status":
                        print(json.dumps(loop.status(), indent=2))
                    else:
                        urgent = line.startswith("/urgent ")
                        loop.messages.deliver(
                            "user",
                            "astra",
                            line.removeprefix("/urgent ") if urgent else line,
                            message_id=uid("input"),
                            metadata={"urgent": urgent},
                        )
            finally:
                loop.stopping = True
                await runner
        else:
            result = await loop.run(watch=args.watch, seconds=args.seconds)
            if result["blocked_actors"] or any(t["status"] == "blocked" for t in result["turns"]):
                print(json.dumps(result, indent=2))
                return 2
        return 0
    finally:
        try:
            await browser.close()
        finally:
            loop.store.close()


def main():
    from bloom_safari.tabs import DEFAULT_TABS

    parser = argparse.ArgumentParser(description="Bloom v4.1 filesystem-agent CLI")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--browser-root",
        type=Path,
        help="Reuse a separately prepared Safari helper root; evidence stays in --root",
    )
    parser.add_argument("--provider", choices=("codex", "openai"), default="codex")
    parser.add_argument(
        "--memory-format",
        choices=("legacy", "semantic"),
        help="Opt in on a fresh workspace; existing memory needs explicit migration",
    )
    parser.add_argument(
        "--evidence-view",
        choices=("legacy", "used-markdown"),
        help="Select evidence presentation for a fresh workspace; later runs retain it",
    )
    parser.add_argument("--browser-mode", choices=("tabs", "windows"), default="tabs")
    parser.add_argument(
        "--browser-tabs", type=int, default=DEFAULT_TABS, help="Concurrent page tabs (default: 6)"
    )
    parser.add_argument(
        "--browser-windows",
        type=int,
        help="Capture windows (default: 6; reusable windows in tabs mode)",
    )
    parser.add_argument(
        "--trusted-tools",
        action="store_true",
        help="Explicitly allow trusted scripts when no OS sandbox exists",
    )
    parser.add_argument("--heartbeat", type=float, default=5.0)
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=180,
        help="Provider network inactivity timeout in seconds",
    )
    parser.add_argument(
        "--request-deadline",
        type=float,
        default=900,
        help="Overall provider request deadline, including active streaming",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    sub.add_parser("status")
    sub.add_parser("usage")
    sub.add_parser("reindex")
    storage = sub.add_parser(
        "storage",
        help="Inspect, losslessly pack, or materialize API payloads; maintenance requires an idle workspace",
    )
    storage.add_argument("operation", choices=("status", "pack", "materialize"))
    sub.add_parser("tasks", help="Inspect stable task origins and recorded assignments")
    memory = sub.add_parser(
        "memory", help="Inspect semantic revisions/exposure or explicitly migrate legacy memory"
    )
    memory.add_argument(
        "operation",
        choices=("status", "read", "history", "prepare-migration", "activate-migration"),
    )
    memory.add_argument("--owner", default="astra")
    memory.add_argument("--path")
    memory.add_argument("--revision")
    memory.add_argument("--migration")
    sub.add_parser("demo")
    deliveries = sub.add_parser(
        "deliveries", help="Inspect authored-send outcomes without inference"
    )
    deliveries.add_argument("actor", nargs="?")
    deliveries.add_argument(
        "--audit", action="store_true", help="Fail on missing/unsettled outcomes"
    )
    browser = sub.add_parser(
        "browser",
        help="Prepare/check the separate v4.1 native helper; setup alone opens the permission UI",
    )
    browser.add_argument("operation", choices=("prepare", "check", "setup", "probe"))
    browser.add_argument("url", nargs="?")
    resume = sub.add_parser(
        "resume", help="Inspect receipts first; explicitly permit another decision after failure"
    )
    resume.add_argument("actor")
    resume.add_argument("--reason", required=True)
    post = sub.add_parser("post")
    post.add_argument("text")
    post.add_argument("--to", default="astra")
    post.add_argument("--id")
    post.add_argument("--urgent", action="store_true")
    post.add_argument(
        "--task", help="Refine a recorded task; an unmarked user message starts a new task"
    )
    post.add_argument(
        "--supersede-task",
        action="append",
        default=[],
        metavar="ORIGIN_ID",
        help="Explicitly stop this recipient's unstarted actions for a recorded task",
    )
    post.add_argument(
        "--supersede-turn",
        action="append",
        default=[],
        metavar="TURN_ID",
        help="Explicitly stop this recipient's unstarted actions from a recorded turn",
    )
    budget = sub.add_parser("budget")
    allowance = budget.add_mutually_exclusive_group(required=True)
    allowance.add_argument("--calls", type=int)
    allowance.add_argument("--unlimited", action="store_true")
    for name in ("run", "chat"):
        run = sub.add_parser(name)
        run.add_argument("--seconds", type=float)
        run.add_argument("--watch", action="store_true")
    inbox = sub.add_parser("inbox")
    inbox.add_argument("recipient", nargs="?", default="user")
    tools = sub.add_parser("tools")
    tools.add_argument("agent", nargs="?", default="astra")
    args = parser.parse_args()
    if args.idle_timeout <= 0 or args.request_deadline <= 0:
        parser.error("Provider timeouts must be positive")
    if args.browser_windows is not None and args.browser_windows < 1:
        parser.error("Browser windows must be positive")
    try:
        if args.command in ("run", "chat", "demo", "resume"):
            raise SystemExit(asyncio.run(execute(args)))
        store = Store(args.root)
        try:
            configure(store, args.evidence_view)
            if args.command not in ("memory", "storage"):
                selected_memory = args.memory_format
                if (
                    args.command == "init"
                    and selected_memory is None
                    and not store.events("agent.created")
                    and not store.by_key("memory-format")
                ):
                    selected_memory = "semantic"
                configure_memory(store, selected_memory)
            if args.command == "memory":
                from .agents import Actor
                from .memory import Memory, Repository
                from .memory_migration import MemoryMigration, inspect

                if args.operation == "prepare-migration":
                    result = MemoryMigration(store).prepare()
                elif args.operation == "activate-migration":
                    result = MemoryMigration(store).activate(args.migration or "")
                elif args.operation == "read":
                    result = Memory(store).read(
                        Actor("astra" if args.owner == "shared" else args.owner),
                        args.owner,
                        args.path,
                        args.revision,
                    )
                elif args.operation == "history":
                    result = [
                        {
                            "revision": "m" + str(row["seq"]),
                            "editor": row["data"].get("editor", args.owner),
                            "files": list(row["data"]["files"]),
                            "at": row["at"],
                        }
                        for row in Repository(store, args.owner).versions()
                        if args.path is None or args.path in row["data"]["files"]
                    ]
                else:
                    result = inspect(store)
                print(json.dumps(result, indent=2, ensure_ascii=False))
            elif args.command == "browser":
                from bloom_safari.safari_helper import SafariHelper, prepare
                from bloom_safari.tab_helper import TabHelper

                helper_class = TabHelper if args.browser_mode == "tabs" else SafariHelper

                browser_root = (args.browser_root or store.root).resolve()

                if args.operation == "prepare":
                    logs = store.root / "logs/browser-prepare" / uid("local")
                    print(
                        json.dumps(prepare(browser_root, logs, helper_class=helper_class), indent=2)
                    )
                elif args.operation == "probe":
                    from .agents import Actor

                    if not args.url:
                        raise ValueError("browser probe requires one URL")
                    Agents(store).bootstrap()

                    async def probe():
                        service = browser_service(args, store)
                        try:
                            return await service(
                                Actor("astra"),
                                {"id": uid("probe")},
                                {"query": "Verify native text/image capture", "urls": [args.url]},
                            )
                        finally:
                            await service.close()

                    result = asyncio.run(probe())
                    print(json.dumps({k: v for k, v in result.items() if k != "sources"}, indent=2))
                    print(
                        json.dumps(
                            {
                                "sources": [
                                    {
                                        k: p.get(k)
                                        for k in (
                                            "id",
                                            "status",
                                            "text_characters",
                                            "text_path",
                                            "images",
                                            "error",
                                        )
                                    }
                                    for p in result["sources"]
                                ]
                            },
                            indent=2,
                        )
                    )
                    if not result["sources"] or any(p["status"] != "ok" for p in result["sources"]):
                        raise SystemExit(2)
                else:
                    print(
                        asyncio.run(helper_class(browser_root / "workspace").call(args.operation))
                    )
            elif args.command == "init":
                Agents(store).bootstrap()
                print(
                    json.dumps(
                        {
                            "root": str(store.root),
                            "agents": [a["id"] for a in Agents(store).all()],
                            "model_calls": 0,
                        }
                    )
                )
            elif args.command == "post":
                task = Tasks(store).get(args.task) if args.task else None
                print(
                    json.dumps(
                        Messages(store).deliver(
                            "user",
                            args.to,
                            args.text,
                            message_id=args.id or uid("input"),
                            metadata={
                                "urgent": args.urgent,
                                **({"origin": task["origin"], "task": task["id"]} if task else {}),
                                **(
                                    {
                                        "supersedes": {
                                            "tasks": args.supersede_task,
                                            "turns": args.supersede_turn,
                                            "reason": args.text,
                                        }
                                    }
                                    if args.supersede_task or args.supersede_turn
                                    else {}
                                ),
                            },
                        )
                    )
                )
            elif args.command == "budget":
                if args.calls is not None and args.calls < 1:
                    raise ValueError("Call allowance must be positive")
                store.event(
                    "budget.granted",
                    "workspace",
                    {"calls": None if args.unlimited else args.calls},
                    key=uid("grant"),
                )
                print("Allowance recorded; no model request started.")
            elif args.command == "deliveries":
                from .outbox import Outbox

                report = Outbox(store).audit(args.actor)
                print(json.dumps(report, indent=2))
                if args.audit and not report["complete"]:
                    raise SystemExit(2)
            elif args.command == "status":
                print(json.dumps(summary(store), indent=2))
            elif args.command == "tasks":
                print(json.dumps(Tasks(store).listing(), indent=2))
            elif args.command == "usage":
                print(
                    json.dumps(
                        {
                            "requests": [
                                {"scope": r["subject"], **r["data"]}
                                for r in store.events("model.started")
                            ],
                            "reported_usage": [
                                r["data"].get("usage") for r in store.events("model.completed")
                            ],
                        },
                        indent=2,
                    )
                )
            elif args.command == "storage":
                from .payloads import maintain

                print(json.dumps(maintain(store, args.operation), indent=2))
            elif args.command == "reindex":
                store.sync(rebuild=True)
                print(json.dumps({"events": len(store.events()), "status": "rebuilt_from_files"}))
            elif args.command == "inbox":
                for package in Messages(store).pending(args.recipient):
                    print(Messages(store).display(package))
            elif args.command == "tools":
                from .tool import discover

                print(json.dumps(discover(Agents(store).path(args.agent) / "tools"), indent=2))
        finally:
            store.close()
    except (ValueError, RuntimeError, PermissionError) as exc:
        print(type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
