"""Scoped Safari capture service. Selection and extraction belong to search.py."""

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bloom41.agents import Agents
from bloom41.store import atomic, digest, encoded, now

from .privacy import clean
from .pages import DEFAULT_WINDOWS, PagePool, PageSkipped, PageBudgetExpired, PageCancelled
from .safari import Safari, NavigationChanged, validate_url
from .timing import MeasuredContext, Timings, recording


def canonical(url):
    validate_url(url)
    p = urlsplit(url)
    query = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")
    ]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(query), ""))


class BrowserService:
    """Fair page windows; callers cannot choose output paths or actors."""

    def __init__(
        self,
        store,
        browser_factory=Safari,
        *,
        browser_workspace=None,
        window_limit=DEFAULT_WINDOWS,
        snapshot_seconds=300,
        clock=time.time,
    ):
        self.store = store
        self.agents = Agents(store)
        self.browser_factory = browser_factory
        self.browser_workspace = (
            Path(browser_workspace).resolve() if browser_workspace else store.root / "workspace"
        )
        self.pages = PagePool(window_limit)
        self.snapshot_seconds = snapshot_seconds
        self.clock = clock
        self.inflight = {}
        self.operations = {}
        self.cancelling = set()
        self.browser_mode = "windows"
        self.window_limit = window_limit
        self.page_info = {}
        self.page_durations = defaultdict(lambda: deque(maxlen=32))

    def page_budget(self, kind):
        values = sorted(self.page_durations[kind])
        if len(values) < 3:
            return 90.0 if kind == "capture" else 40.0
        observed = values[min(len(values) - 1, int(len(values) * 0.9))]
        return max(30.0 if kind == "capture" else 10.0, observed * 1.15 + 5)

    async def close(self):
        await self.cancel_jobs(set(self.operations.values()))

    async def cancel_jobs(self, job_ids):
        tasks = [task for task, job in self.operations.items() if job in job_ids]
        for task in tasks:
            if task not in self.cancelling:
                self.cancelling.add(task)
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @asynccontextmanager
    async def window(
        self, actor, job, operation, page_id, url, *, kind, direct=False, deadline=None
    ):
        details = {
            "operation": operation,
            "job": job["id"],
            "page": page_id,
            "url": url,
            "kind": kind,
            "direct": direct,
            "window_limit": self.window_limit,
            "page_limit": self.pages.limit,
            "browser_mode": self.browser_mode,
        }
        self.page_info[page_id] = {**details, "owner": actor.scope, "status": "queued"}
        queued = time.monotonic()
        timing = Timings()
        self.store.event("web.page_queued", actor.scope, details, key="web-page-queued:" + page_id)
        status = "cancelled"
        try:
            with recording(timing):
                async with self.pages.slot(
                    operation,
                    page_id,
                    direct=direct,
                    deadline=deadline,
                    required_seconds=lambda: self.page_budget(kind),
                ):
                    details["remaining_seconds"] = (
                        round(deadline - time.monotonic(), 3) if deadline else None
                    )
                    details["start_budget_seconds"] = round(self.page_budget(kind), 3)
                    self.page_info[page_id]["status"] = "running"
                    admitted = time.monotonic()
                    async with self.open_page(actor, details, queued) as browser:
                        yield browser
                    self.page_durations[kind].append(time.monotonic() - admitted)
                status = "completed"
        except PageSkipped as exc:
            status = "skipped" if isinstance(exc, PageBudgetExpired) else "cancelled"
            details["error"] = str(exc)
            raise
        except Exception as exc:
            status = "failed"
            details["error"] = type(exc).__name__ + ": " + clean(str(exc))
            raise
        finally:
            self.page_info[page_id]["status"] = status
            self.store.event(
                "web.page_finished",
                actor.scope,
                {
                    **details,
                    "status": status,
                    "elapsed_seconds": round(time.monotonic() - queued, 3),
                    "timings": timing.result(),
                },
                key="web-page-finished:" + page_id,
            )

    @asynccontextmanager
    async def open_page(self, actor, details, queued):
        operation, page_id = details["operation"], details["page"]
        details["queue_seconds"] = round(time.monotonic() - queued, 3)
        self.store.event(
            "web.page_started", actor.scope, details, key="web-page-started:" + page_id
        )
        async with MeasuredContext(
            self.browser_factory(self.browser_workspace, operation + "/" + page_id)
        ) as browser:
            details["window_id"] = getattr(browser, "window", None)
            if getattr(browser, "slot", None) is not None:
                details["tab_slot"] = browser.slot
            self.store.event(
                "web.page_opened", actor.scope, details, key="web-page-opened:" + page_id
            )
            yield browser

    def snapshot_key(self, actor, url, geometry):
        return digest(encoded([actor.agent, canonical(url), geometry]))

    def snapshot(self, key):
        row = self.store.latest("web.snapshot", key)
        if (
            row
            and 0
            <= self.clock() - datetime.fromisoformat(row["at"]).timestamp()
            < self.snapshot_seconds
        ):
            return self.store.json(row["data"]["source"])
        return None

    def copy_snapshot(self, actor, job, operation, source, prior, folder, export, mode):
        # Re-export authorized immutable originals, not another fork's writable paths.
        images = []
        for index, item in enumerate(prior.get("images", [])):
            path = folder / (f"reused-{index:02d}" + Path(item["path"]).suffix)
            atomic(path, self.store.read({"sha256": item["sha256"]}))
            images.append({**item, "path": str(path)})
        page = {
            **prior,
            "text": self.store.read({"sha256": prior["text_hash"]}).decode(),
            "images": images,
            "reused_from": {
                "source_id": prior["id"],
                "operation": prior["operation_id"],
                "captured_at": prior.get("captured_at"),
                "mode": mode,
            },
        }
        result = self.save(actor, job, operation, source, page, folder, export)
        self.store.event(
            "web.source_reused",
            actor.scope,
            {"source_id": source["id"], "from": page["reused_from"]},
            key="web-reused:" + source["id"],
        )
        return result

    async def stream(self, actor, job, args, emit):
        return await self(actor, job, args, emit=emit)

    def retain(self, actor, operation, source_id, path, raw, media):
        ref = self.store.put(raw, media)
        if path.exists() and path.read_bytes() != raw:
            raise ValueError("Captured source path already has different bytes")
        atomic(path, raw)
        self.store.event(
            "web.file",
            actor.scope,
            {"operation": operation, "source_id": source_id, "path": str(path), "source": ref},
            key="web-file:" + digest(encoded([operation, str(path)])),
        )
        return ref

    def save(self, actor, job, operation, source, page, folder, export):
        manifest = {
            **clean(page),
            **source,
            "requested_url": source["url"],
            "url": page.get("url", source["url"]),
            "title": page.get("title") or source.get("title", ""),
            "operation_id": operation,
            "scope": actor.scope,
            "job": job["id"],
            "turn": job.get("turn"),
        }
        if urlsplit(manifest["url"]).scheme not in ("http", "https"):
            manifest["status"] = "capture_failed"
            manifest["error"] = (
                "Safari ended on an internal error page instead of the requested web document: "
                + manifest["url"]
            )
        text = manifest.pop("text", "")
        ref = self.retain(
            actor, operation, source["id"], folder / "page.txt", text.encode(), "text/plain"
        )
        atomic(export / "page.txt", text.encode())
        manifest.update(
            text_path=str(export / "page.txt"),
            text_hash=ref["sha256"],
            text_characters=len(text),
            original_text_path=str(folder / "page.txt"),
        )
        images = []
        for index, item in enumerate(page.get("images", [])):
            path = Path(item["path"])
            if not path.resolve().is_relative_to(folder.resolve()):
                raise ValueError("Browser image escaped its capture folder")
            raw = path.read_bytes()
            ref = self.retain(
                actor, operation, source["id"], path, raw, item.get("mime", "image/png")
            )
            destination = export / (f"image-{index:02d}" + path.suffix)
            atomic(destination, raw)
            images.append(
                {
                    **item,
                    "path": str(destination),
                    "original_path": str(path),
                    "sha256": ref["sha256"],
                    "source_id": source["id"],
                }
            )
        manifest.update(images=images, metadata_path=str(export / "source.json"))
        ref = self.retain(
            actor,
            operation,
            source["id"],
            folder / "source.json",
            encoded(manifest),
            "application/json",
        )
        atomic(export / "source.json", encoded(manifest))
        self.store.event(
            "web.source",
            actor.scope,
            {
                "operation": operation,
                "source": ref,
                "source_id": source["id"],
                "status": manifest["status"],
            },
            key="web-source:" + source["id"],
        )
        return manifest

    async def discover(self, open_page, query, operation, *, max_sources=5):
        candidates, seen, pages = [], set(), []
        for index in range(4):
            url = "https://www.google.com/search?" + urlencode(
                {"q": query, "num": 10, "start": index * 10}
            )
            async with open_page(f"{operation}_discovery_{index}", url) as browser:
                page = await browser.discover_page(url)
            pages.append(
                {
                    "url": page["url"],
                    "results": page.get("results", []),
                    "notice": page.get("page_notice", ""),
                    "status": page.get("search_status")
                    or ("ok" if page.get("results") else "unrecognized"),
                    "diagnostics": page.get("diagnostics", {}),
                    "error": page.get("discovery_error"),
                    "captured_at": now(),
                }
            )
            fresh = 0
            for hit in page.get("results", []):
                try:
                    target = canonical(hit["url"])
                except ValueError:
                    continue
                if target in seen:
                    continue
                seen.add(target)
                fresh += 1
                candidates.append(
                    {
                        "id": "source_" + digest(encoded([operation, target]))[:24],
                        "rank": len(candidates) + 1,
                        "url": target,
                        "title": hit.get("title", ""),
                        "snippet": hit.get("snippet", ""),
                    }
                )
                if len(candidates) == max_sources:
                    break
            if (
                pages[-1]["status"] not in ("ok", "no_results")
                or len(candidates) == max_sources
                or not fresh
                or len(page.get("results", [])) < 10
            ):
                break
        return candidates, pages

    async def __call__(self, actor, job, args, *, emit=None):
        if "control" in args:
            return self.control(actor, job, args)
        task = asyncio.current_task()
        self.operations[task] = job["id"]
        try:
            return await self.capture_operation(actor, job, args, emit=emit)
        finally:
            self.operations.pop(task, None)
            self.cancelling.discard(task)

    def control(self, actor, job, args):
        self.agents.get(actor)
        if set(args) - {"control", "pages"}:
            raise ValueError("Browser page control does not accept capture arguments")
        action, pages = args["control"], args.get("pages", [])
        if action not in ("list", "promote", "cancel"):
            raise ValueError("Choose list, promote or cancel")
        if (
            not isinstance(pages, list)
            or len(pages) > 100
            or not all(isinstance(p, str) for p in pages)
        ):
            raise ValueError("pages must be a list of at most 100 page IDs")
        pages = list(dict.fromkeys(pages))
        if action == "list":
            if pages:
                raise ValueError("List takes no page IDs")
            return {
                "pages": [
                    dict(p)
                    for p in self.page_info.values()
                    if p["owner"] == actor.scope and p["status"] in ("queued", "running")
                ]
            }
        if not pages:
            raise ValueError("Select at least one queued page")
        key = "web-page-control:" + digest(encoded([job["id"], args]))
        old = self.store.by_key(key + ":completed")
        if old:
            if old["subject"] != actor.scope:
                raise PermissionError("Browser page receipt belongs to another identity")
            return old["data"]
        if self.store.by_key(key):
            raise RuntimeError("Unsettled browser-page control retained; inspect before repeating")
        # Check the entire selection before any mutation. The authenticated
        # execution scope, not a supplied owner/job name, grants authority.
        if any(p not in self.page_info or self.page_info[p]["owner"] != actor.scope for p in pages):
            raise PermissionError("Browser pages must belong to this execution identity")
        plan = []
        for page in pages:
            shared = next((s for s in self.inflight.values() if s["page"] == page), {})
            status = (
                "not_queued"
                if page not in self.pages.waiting
                else (
                    "shared_capture_preserved"
                    if action == "cancel" and shared.get("joiners", 0)
                    else action
                )
            )
            plan.append({"page": page, "status": status})
        self.store.event(
            "web.page_control_requested",
            actor.scope,
            {"action": action, "pages": plan, "job": job["id"]},
            key=key,
        )
        for item in plan:
            if item["status"] == "promote":
                self.pages.promote(item["page"])
                self.page_info[item["page"]]["direct"] = True
                item["status"] = "promoted"
            elif item["status"] == "cancel":
                self.pages.cancel_queued(item["page"])
                self.page_info[item["page"]]["status"] = "cancelled"
                item["status"] = "cancelled"
        result = {"action": action, "pages": plan}
        self.store.event("web.page_control_completed", actor.scope, result, key=key + ":completed")
        return result

    async def capture_operation(self, actor, job, args, *, emit=None):
        if set(args) - {"query", "urls", "start", "width", "height", "refresh", "max_sources"}:
            raise ValueError("Unknown browser capture option")
        query = args.get("query", "")
        max_sources = args.get("max_sources", 5)
        if type(max_sources) is not int or not 1 <= max_sources <= 20:
            raise ValueError("max_sources must be an integer from 1 to 20")
        urls = args.get("urls")
        if urls is not None and (not isinstance(urls, list) or not 1 <= len(urls) <= 20):
            raise ValueError("Direct capture takes 1–20 URLs")
        if not isinstance(query, str) or len(query) > 2000 or (not urls and not query.strip()):
            raise ValueError(
                "Discovery needs a query of1–2000 characters; direct URLs do not require a query"
            )
        if urls:
            urls = list(dict.fromkeys(canonical(u) for u in urls))
        refresh = args.get("refresh", False)
        if type(refresh) is not bool:
            raise ValueError("refresh must be a boolean")
        geometry = {
            k: args.get(k, default)
            for k, default in (("start", 0), ("width", 512), ("height", 2048))
        }
        if (
            type(geometry.get("start", 0)) is not int
            or geometry.get("start", 0) < 0
            or geometry.get("width", 512) not in (512, 1024)
            or geometry.get("height", 2048) not in (512, 1024, 2048, 4096)
        ):
            raise ValueError("Invalid capture geometry")
        operation = "web_" + digest(encoded([job["id"], args]))[:24]
        old = self.store.by_key("web-completed:" + operation)
        if old:
            result = self.store.json(old["data"]["result"])
            if emit:
                for source in result["sources"]:
                    await emit(
                        {"kind": "source", "source": source, "source_count": len(result["sources"])}
                    )
            return result
        if self.store.by_key("web-started:" + operation):
            raise RuntimeError(
                "Unsettled Safari operation retained; do not replay accepted navigation"
            )
        self.store.event(
            "web.started",
            actor.scope,
            {
                "job": job["id"],
                "turn": job.get("turn"),
                "operation": operation,
                "query": query,
                "urls": urls,
                "max_sources": max_sources,
            },
            key="web-started:" + operation,
        )
        folder = self.store.root / "artifacts/web" / now()[:10] / operation
        export = self.agents.path(actor) / "work/.sources/web" / operation
        sources, candidates, pages, error = [], [], [], None
        discovery_error = None
        discovered = bool(urls)
        started = time.monotonic()
        deadline = started + 720

        async def ready(manifest):
            sources.append(manifest)
            if emit:
                await emit({"kind": "source", "source": manifest, "source_count": len(candidates)})

        async def reuse(source):
            if refresh:
                return False
            key = self.snapshot_key(actor, source["url"], geometry)
            prior = self.snapshot(key)
            mode = "recent"
            if prior is None and key in self.inflight:
                shared = self.inflight[key]
                if urls and self.pages.promote(shared["page"]):
                    self.store.event(
                        "web.page_promoted",
                        actor.scope,
                        {
                            "operation": operation,
                            "page": shared["page"],
                            "reason": "direct URL join",
                        },
                        key="web-page-promoted:" + operation + ":" + shared["page"],
                    )
                shared["joiners"] = shared.get("joiners", 0) + 1
                try:
                    prior = await asyncio.shield(shared["result"])
                finally:
                    shared["joiners"] -= 1
                if prior is None:
                    raise RuntimeError(
                        "Shared capture stopped without a source receipt; no automatic replay"
                    )
                mode = "in_flight"
            if prior is None:
                return False
            await ready(
                self.copy_snapshot(
                    actor,
                    job,
                    operation,
                    source,
                    prior,
                    folder / source["id"],
                    export / source["id"],
                    mode,
                )
            )
            return True

        async def capture(source):
            if await reuse(source):
                return
            destination = folder / source["id"]
            key = self.snapshot_key(actor, source["url"], geometry)
            shared = {"result": asyncio.get_running_loop().create_future(), "page": source["id"]}
            # Claim before waiting for a window, so overlapping searches join
            # queued pages too. An explicit refresh remains an independent capture.
            if not refresh:
                self.inflight[key] = shared
            try:
                try:
                    async with self.window(
                        actor,
                        job,
                        operation,
                        source["id"],
                        source["url"],
                        kind="capture",
                        direct=bool(urls),
                        deadline=deadline,
                    ) as browser:
                        try:
                            page = await browser.capture(source["url"], destination, **geometry)
                        except NavigationChanged:
                            await browser.reset()
                            page = await browser.capture(
                                source["url"], destination / "navigation-retry", **geometry
                            )
                except Exception as exc:
                    page = {
                        "status": "capture_skipped"
                        if isinstance(exc, PageBudgetExpired)
                        else "capture_cancelled"
                        if isinstance(exc, PageCancelled)
                        else "capture_failed",
                        "url": source["url"],
                        "text": "",
                        "images": [],
                        "error": clean(str(exc)),
                        "captured_at": now(),
                        "coverage": {"text": "Not inspected: capture failed"},
                    }
                manifest = self.save(
                    actor, job, operation, source, page, destination, export / source["id"]
                )
                if manifest["status"] == "ok":
                    original = self.store.by_key("web-source:" + source["id"])["data"]["source"]
                    self.store.event(
                        "web.snapshot",
                        key,
                        {"source": original, "owner": actor.agent, "geometry": geometry},
                        key="web-snapshot:" + source["id"],
                    )
                shared["result"].set_result(manifest)
                await ready(manifest)
            finally:
                if not shared["result"].done():
                    shared["result"].set_result(None)
                if self.inflight.get(key) is shared:
                    del self.inflight[key]

        if urls:
            candidates = [
                {
                    "id": "source_" + digest(encoded([operation, u]))[:24],
                    "rank": n + 1,
                    "url": u,
                    "title": "",
                }
                for n, u in enumerate(urls)
            ]
            self.retain(
                actor,
                operation,
                None,
                folder / "discovery.json",
                encoded({"candidates": candidates, "pages": pages}),
                "application/json",
            )
        tasks = []
        cancelled = False
        try:
            async with asyncio.timeout_at(deadline):
                if not urls:

                    def open_page(page_id, url):
                        return self.window(
                            actor, job, operation, page_id, url, kind="discovery", deadline=deadline
                        )

                    candidates, pages = await self.discover(
                        open_page, query, operation, max_sources=max_sources
                    )
                    failures = [p for p in pages if p["status"] not in ("ok", "no_results")]
                    discovered = bool(pages) and not failures
                    if failures:
                        discovery_error = error = "; ".join(
                            dict.fromkeys(
                                p.get("error")
                                or "Search results could not be extracted; no empty-result claim is supported."
                                for p in failures
                            )
                        )
                    self.retain(
                        actor,
                        operation,
                        None,
                        folder / "discovery.json",
                        encoded({"candidates": candidates, "pages": pages}),
                        "application/json",
                    )
                self.store.event(
                    "web.candidates",
                    actor.scope,
                    {"operation": operation, "job": job["id"], "candidates": candidates},
                    key="web-candidates:" + operation,
                )
                tasks = [asyncio.create_task(capture(source)) for source in candidates]
                if emit:
                    await emit(
                        {
                            "kind": "candidates",
                            "operation": operation,
                            "candidates": candidates,
                            "source_count": len(candidates),
                        }
                    )
                results = await asyncio.gather(*tasks, return_exceptions=True)
                failures = [r for r in results if isinstance(r, BaseException)]
                if failures:
                    error = "; ".join(
                        dict.fromkeys(type(e).__name__ + ": " + clean(str(e)) for e in failures)
                    )
        except asyncio.CancelledError:
            if asyncio.current_task() not in self.cancelling:
                raise
            cancelled = True
            error = "Cancellation requested; browser operation stopped"
        except Exception as exc:
            error = type(exc).__name__ + ": " + clean(str(exc))
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.pages.forget(operation)
        self.retain(
            actor,
            operation,
            None,
            folder / "discovery.json",
            encoded({"candidates": candidates, "pages": pages}),
            "application/json",
        )
        sources.sort(key=lambda source: source["rank"])
        requested = len(urls) if urls else max_sources
        result = {
            "status": "cancelled"
            if cancelled
            else "captured"
            if sources
            else "discovery_failed"
            if not urls and not discovered
            else "no_results"
            if not urls and pages and all(p["status"] == "no_results" for p in pages)
            else "capture_failed",
            "query": query,
            "operation": operation,
            "search_receipt": {"operation": operation, "job": job["id"], "turn": job.get("turn")},
            "sources": sources,
            "reused_sources": sum(bool(source.get("reused_from")) for source in sources),
            "requested_candidates": requested,
            "candidate_limit": requested,
            "limit_reached": len(candidates) == requested,
            "candidate_count": len(candidates),
            "discovery_complete": discovered,
            "discovery_limitation": None
            if discovered
            else discovery_error
            or error
            or "Discovery did not finish; see error. No invented candidates.",
            "capture_complete": not cancelled
            and len(sources) == len(candidates)
            and not any(s["status"] in ("capture_skipped", "capture_cancelled") for s in sources)
            and bool(candidates),
            "error": error,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
        ref = self.retain(
            actor, operation, None, folder / "capture.json", encoded(result), "application/json"
        )
        self.store.event(
            "web.completed",
            actor.scope,
            {"operation": operation, "result": ref},
            key="web-completed:" + operation,
        )
        return result
