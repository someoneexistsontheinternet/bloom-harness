"""Capture fixed local documents in ordinary Safari; no model calls or external pages."""

import argparse
import asyncio
from collections import Counter
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid

import bloom_safari
from bloom41.agents import Actor, Agents
from bloom41.jobs import Jobs
from bloom41.loop import Loop
from bloom41.store import Store
from bloom_safari.safari_helper import SafariHelper
from bloom_safari.service import BrowserService
from bloom_safari.tab_helper import TabHelper
from bloom_safari.tab_service import TabBrowserService


def document(number):
    sections = "".join(
        f"<section><h2>Section {i}</h2><p>page-{number}-marker-{i}. "
        "This paragraph is retained evidence for the browser capture benchmark. "
        "Every section must survive extraction, including sections beyond the image range. "
        "The page contains a fixed header, a table, an illustration and a later DOM addition."
        "</p></section>"
        for i in range(12)
    )
    return (
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>Capture fixture {number}</title><style>"
        "body{margin:0;font:16px/1.45 sans-serif;color:#172535;background:white}"
        "header{position:fixed;top:0;left:0;right:0;height:48px;background:#17324f;color:white;z-index:10}"
        "article{padding:60px 24px 24px}section{min-height:320px}h1{font-size:27px}"
        "table{border-collapse:collapse;width:100%}td,th{border:1px solid #557;padding:8px}"
        "</style><header>STICKY HEADER — capture once</header><article>"
        f"<h1>Capture fixture {number}</h1><p>Native image and complete document evidence.</p>"
        '<svg xmlns="http://www.w3.org/2000/svg" width="440" height="220" viewBox="0 0 440 220">'
        '<rect width="220" height="110" fill="#ed9c9c"/><rect x="220" width="220" height="110" fill="#8dc8ee"/>'
        '<rect y="110" width="220" height="110" fill="#a2dda2"/><rect x="220" y="110" width="220" height="110" fill="#f6d774"/>'
        '<text x="24" y="65" font-size="28">Native structure</text></svg>'
        "<table><caption>Comparison values</caption><tr><th>Item</th><th>Value</th></tr>"
        "<tr><td>Alpha</td><td>173</td></tr><tr><td>Beta</td><td>291</td></tr></table>"
        + sections
        + '</article><script>let added=false;addEventListener("scroll",()=>{'
        'if(scrollY>100&&!added){added=true;let p=document.createElement("p");'
        'p.textContent="LAZY-MARKER: material appended after scrolling must be retained.";'
        'document.querySelector("article").appendChild(p)}});</script>'
    ).encode()


class HistoryLoad:
    """Replay read-only scheduler lookups on this event loop, without agent effects."""

    def __init__(self, workspace):
        self.store = Store.__new__(Store)  # Do not bootstrap or recover the retained run.
        self.store.db = sqlite3.connect(f"file:{workspace}/index.sqlite3?mode=ro", uri=True)
        self.store.db.row_factory = sqlite3.Row
        self.store.db.execute("PRAGMA query_only=ON")
        self.store.projections = {}
        self.loop = Loop.__new__(Loop)
        self.loop.store = self.store
        self.jobs = Jobs.__new__(Jobs)
        self.jobs.store = self.store
        self.actors = [Actor(r["subject"]) for r in self.store.events("agent.created")]
        self.actors += [
            Actor(r["data"]["owner"], r["subject"]) for r in self.store.events("branch.created")
        ]
        self.report = {"workspace": str(workspace), "scopes": len(self.actors), "iterations": []}
        self.stopped = False

    async def run(self):
        while not self.stopped:
            began = time.monotonic()
            for actor in self.actors:
                self.loop.turns(actor)
                self.loop.turns(actor)
            self.jobs.states()
            self.jobs.states()
            self.report["iterations"].append(time.monotonic() - began)
            await asyncio.sleep(0.25)

    def close(self):
        self.store.db.close()


async def execute(args):
    imported = Path(bloom_safari.__file__).resolve()
    if args.source_root:
        assert imported.is_relative_to(args.source_root.resolve()), imported
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    browser_root = args.browser_root.resolve()
    helper = TabHelper(browser_root / "workspace")
    before = (await helper.call("status")).strip()
    await (helper if args.mode == "tabs" else SafariHelper(browser_root / "workspace")).call(
        "check"
    )
    native, request_times = [], []
    current = ContextVar("benchmark_native", default=None)
    original_call, original_retire = SafariHelper.call, SafariHelper.retire

    async def observe(self, action, *values, **options):
        data = {"action": action, "submitted_at": time.time()}
        start = time.monotonic()
        token = current.set(data)
        try:
            result = await original_call(self, action, *values, **options)
            data["ok"] = True
            return result
        except BaseException:
            data["ok"] = False
            raise
        finally:
            data["seconds"] = time.monotonic() - start
            native.append(data)
            current.reset(token)

    def retire(self, folder, failed=False):
        data = current.get()
        if data is not None:
            try:
                request = json.loads((folder / "request.json").read_text())
                response = json.loads((folder / "response.json").read_text())
                started = json.loads((folder / "started.json").read_text())
                if (
                    request.get("caller_pid") == os.getpid()
                    and response["at"] >= data["submitted_at"]
                ):
                    data["queue_seconds"] = response["at"] - data["submitted_at"]
                    if started.get("stage") == "executing":
                        data["execution_seconds"] = (
                            folder / "response.json"
                        ).stat().st_mtime - started["at"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return original_retire(self, folder, failed=failed)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if not self.path.startswith("/page/"):
                self.send_error(404)
                return
            number = self.path.rsplit("/", 1)[-1]
            request_times.append({"page": number, "at": time.time()})
            time.sleep(0.5)
            body = document(number)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = Store(output / "workspace")
    Agents(store).bootstrap()
    options = {"browser_workspace": browser_root / "workspace", "window_limit": args.windows}
    service = (
        TabBrowserService(store, tab_limit=args.pages, **options)
        if args.mode == "tabs"
        else BrowserService(store, **options)
    )
    identity = "benchmark-" + uuid.uuid4().hex
    urls = [f"http://127.0.0.1:{server.server_port}/page/{n}" for n in range(args.pages)]
    result, error, elapsed = None, None, None
    started_at = datetime.now(timezone.utc).isoformat()
    start = time.monotonic()
    SafariHelper.call, SafariHelper.retire = observe, retire
    history = HistoryLoad(args.history_workspace) if args.history_workspace else None
    history_task = asyncio.create_task(history.run()) if history else None
    try:
        result = await service(
            Actor("astra"), {"id": identity}, {"urls": urls, "height": 2048, "refresh": True}
        )
        elapsed = time.monotonic() - start
    except BaseException as exc:
        error = type(exc).__name__ + ": " + str(exc)
        raise
    finally:
        cleanup = time.monotonic()
        try:
            await service.close()
        finally:
            close_seconds = time.monotonic() - cleanup
            if history:
                history.stopped = True
                try:
                    await history_task
                finally:
                    history.close()
            SafariHelper.call, SafariHelper.retire = original_call, original_retire
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            after = (await helper.call("status")).strip()
            assert not store.events("model.started")
            finished = store.events("web.page_finished")
            pools = store.events("web.pool_closed")
            owned_cleanup = []
            for receipt in store.events("web.page_opened"):
                detail = receipt["data"]
                base = browser_root / "workspace/web"
                if args.mode == "tabs":
                    base /= "tabs/operations"
                path = base / detail["operation"] / detail["page"] / "browser.json"
                state = json.loads(path.read_text())
                owned_cleanup.append(
                    {
                        "path": str(path),
                        "status": state["status"],
                        "retired_closed": all(
                            w["status"] == "closed" for w in state.get("retired_windows", [])
                        ),
                    }
                )
            store.close()
            sources = (result or {}).get("sources", [])
            checks = []
            for source in sources:
                number = source["url"].rsplit("/", 1)[-1]
                text = Path(source["original_text_path"]).read_text()
                coverage = source.get("capture_coverage", [])
                checks.append(
                    {
                        "page": number,
                        "status": source["status"],
                        "all_text": all(f"page-{number}-marker-{i}" in text for i in range(12)),
                        "table_values": "173" in text and "291" in text,
                        "lazy_text": "LAZY-MARKER" in text,
                        "image": bool(source.get("images"))
                        and source["images"][0]["height"] == 2048,
                        "coverage": bool(coverage)
                        and coverage[0]["start_y"] == 0
                        and coverage[-1]["end_y"] == 2048
                        and all(a["end_y"] == b["start_y"] for a, b in zip(coverage, coverage[1:])),
                        "segments": len(coverage),
                        "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                    }
                )
            passed = (
                len(checks) == args.pages
                and not error
                and all(
                    c["status"] == "ok"
                    and all(
                        c[k] for k in ("all_text", "table_values", "lazy_text", "image", "coverage")
                    )
                    for c in checks
                )
            )
            passed = passed and all(
                s["status"] == ("released" if args.mode == "tabs" else "closed")
                and s["retired_closed"]
                for s in owned_cleanup
            )
            passed = (
                passed
                and before == after
                and all(r["data"]["status"] == "completed" for r in finished)
            )
            if args.mode == "tabs":
                passed = (
                    passed and bool(pools) and all(r["data"]["status"] == "closed" for r in pools)
                )
            report = {
                "mode": args.mode,
                "windows": args.windows,
                "pages": args.pages,
                "source_root": str(imported.parent.parent),
                "source_label": args.label,
                "started_at": started_at,
                "capture_seconds": elapsed,
                "pool_close_seconds": close_seconds,
                "before": before,
                "after": after,
                "checks": checks,
                "passed": bool(passed),
                "native_calls": len(native),
                "native_action_counts": dict(Counter(x["action"] for x in native)),
                "native_timings": native,
                "request_times": request_times,
                "page_receipts": finished,
                "owned_cleanup": owned_cleanup,
                "sources": sources,
                "error": error,
                "model_requests": 0,
                "history_load": history.report if history else None,
                "limits": "Local deterministic pages do not reproduce real-site network/challenge variance. Optional history load repeats retained turn/job lookups, not a complete scheduler tick. Before/after counts supplement owned cleanup receipts.",
            }
            (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
            print(
                json.dumps(
                    {
                        k: report[k]
                        for k in (
                            "mode",
                            "source_label",
                            "capture_seconds",
                            "pool_close_seconds",
                            "native_calls",
                            "passed",
                            "error",
                        )
                    }
                ),
                flush=True,
            )
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--mode", choices=("windows", "tabs"), required=True)
    parser.add_argument("--windows", type=int, required=True)
    parser.add_argument("--pages", type=int, default=6)
    parser.add_argument("--label", required=True)
    parser.add_argument("--history-workspace", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.windows <= args.pages <= 12:
        parser.error("Require 1 <= windows <= pages <= 12")
    if args.dry_run:
        print(
            json.dumps(
                {
                    "mode": args.mode,
                    "windows": args.windows,
                    "pages": args.pages,
                    "model_calls": 0,
                    "browser_calls": 0,
                    "output": str(args.output),
                    "history_workspace": str(args.history_workspace)
                    if args.history_workspace
                    else None,
                }
            )
        )
        return 0
    return asyncio.run(execute(args))


if __name__ == "__main__":
    raise SystemExit(main())
