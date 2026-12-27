"""Owned fixed tab slots with overlapping navigation and per-window captures."""

import asyncio
from dataclasses import dataclass, field
import fcntl
import json
from pathlib import Path
import re
import time
import uuid
from urllib.parse import parse_qs, urlsplit, urlunsplit

from .safari import NavigationChanged, Safari, lease, validate_url
from .store import atomic, encoded, now
from .tab_helper import TabHelper
from .privacy import clean
from .timing import phase

DEFAULT_CAPTURE_WINDOWS = 6
DEFAULT_TABS = 6


def navigation_url(url):
    """WebKit spells an HTTP origin's empty path as '/'; preserve everything else."""
    parsed = urlsplit(url)
    if parsed.scheme in ("http", "https") and parsed.netloc and not parsed.path:
        return urlunsplit(parsed._replace(path="/"))
    return url


def google_redirect(url):
    """A search result hop is not the destination document to capture/lease."""
    parsed = urlsplit(url)
    return bool(
        re.fullmatch(r"(?:[a-z0-9-]+\.)*google\.[a-z.]+", parsed.hostname or "")
        and parsed.path in ("/goto", "/url")
        and (parse_qs(parsed.query).get("url") or parse_qs(parsed.query).get("q"))
    )


async def acknowledged(awaitable):
    """Retain an accepted native effect's result before propagating cancellation."""
    task = asyncio.create_task(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


@dataclass
class PoolWindow:
    token: str
    slots: int
    window: int | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    status: str = "opening"
    capture_request: tuple | None = None
    capture_observed: tuple | None = None

    @property
    def args(self):
        return self.window, self.token, self.slots

    def idle(self, slot):
        return f"about:blank#bloom-slot-{self.token}-{slot}"


class TabPool:
    def __init__(
        self,
        workspace,
        *,
        windows=DEFAULT_CAPTURE_WINDOWS,
        tabs=DEFAULT_TABS,
        helper=None,
        event=None,
    ):
        if type(windows) is not int or type(tabs) is not int or not 1 <= windows <= tabs <= 32:
            raise ValueError("Require 1 <= browser windows <= tabs <= 32")
        if (tabs + windows - 1) // windows > 16:
            raise ValueError("At most 16 page slots per window")
        self.workspace = Path(workspace)
        self.helper = helper or TabHelper(workspace)
        self.window_limit, self.tab_limit = windows, tabs
        self.identity = uuid.uuid4().hex
        self.directory = self.helper.web / "pools" / self.identity
        self.windows = []
        self.available = asyncio.Queue()
        self.changed = asyncio.Event()
        self.active = {}
        self.start_lock = asyncio.Lock()
        self.lifetime = None
        self.closed = False
        self.broken = False
        self.event = event or (lambda *_: None)

    def checkpoint(self, status, **extra):
        data = {
            "pool": self.identity,
            "status": status,
            "at": now(),
            "windows": [
                {"window": w.window, "token": w.token, "slots": w.slots, "status": w.status}
                for w in self.windows
            ],
            "active": dict(self.active),
            "broken": self.broken,
            **extra,
        }
        atomic(self.directory / "pool.json", encoded(data))
        return data

    async def start(self):
        async with self.start_lock:
            if self.closed:
                raise RuntimeError("Tab pool is closed")
            if self.windows:
                return
            self.directory.mkdir(parents=True, exist_ok=True)
            self.lifetime = lease(self.workspace / "web/safari.lock", fcntl.LOCK_SH)
            await self.lifetime.__aenter__()
            self.checkpoint("opening")
            try:
                for index in range(self.window_limit):
                    count = self.tab_limit // self.window_limit + (
                        index < self.tab_limit % self.window_limit
                    )
                    window = PoolWindow(uuid.uuid4().hex, count)
                    self.windows.append(window)
                    self.checkpoint("opening")

                    async def open_window():
                        window.window = int(await self.helper.call("open", window.token, count))
                        self.checkpoint("initializing")
                        await self.helper.call("init", *window.args)
                        window.status = "idle"

                    await acknowledged(open_window())
                for slot in range(1, max(w.slots for w in self.windows) + 1):
                    for window in self.windows:
                        if slot <= window.slots:
                            self.available.put_nowait((window, slot))
                self.event("web.pool_started", self.checkpoint("ready"))
            except BaseException:
                await self.close()
                raise

    async def acquire(self, page):
        await self.start()
        while True:
            if self.closed:
                raise RuntimeError("Tab pool is closed")
            if self.broken:
                raise RuntimeError("Tab pool ownership changed; no usable windows remain")
            try:
                window, slot = self.available.get_nowait()
            except asyncio.QueueEmpty:
                if not self.active:
                    raise RuntimeError("No usable idle tab slots remain") from None
                # Admission still has its configured ceiling after a quarantine.
                # Wait for surviving capacity, or wake and fail when all is lost.
                self.changed.clear()
                await self.changed.wait()
                continue
            if window.status != "cleanup_needs_review":
                break
        token = uuid.uuid4().hex
        self.active[token] = {"page": page, "window": window.window, "slot": slot}
        self.checkpoint("active")
        return window, slot, token

    async def release(self, page):
        window = page.pool_window
        if page.tab_token not in self.active:
            return
        try:
            if page.capturing:
                raise RuntimeError("Cannot release a document during its visible capture")
            # Reset only this leased slot; it neither selects a tab nor resizes
            # the window. Other slots can continue capturing while it drains.
            target = page.navigation_target or page.last_url
            try:
                await self.helper.call(
                    "reset", *window.args, page.slot, page.tab_token, page.last_url, target
                )
            except RuntimeError as exc:
                canonical = navigation_url(target)
                if canonical == target or "Tab URL changed" not in str(exc):
                    raise
                # The first call rejected its URL precondition before mutation.
                # The same native ownership guards check this exact equivalent URL.
                await self.helper.call(
                    "reset", *window.args, page.slot, page.tab_token, page.last_url, canonical
                )
                self.event(
                    "web.page_reset_recovered",
                    {
                        "pool": self.identity,
                        "lease": page.tab_token,
                        "page": page.operation,
                        "window_id": window.window,
                        "reason": "HTTP origin path normalization",
                    },
                )
            async with asyncio.timeout(10):
                while True:
                    state = await page.state()
                    if state["native_url"] == state["url"] == window.idle(page.slot):
                        break
                    await asyncio.sleep(0.05)
            page.checkpoint("released")
            self.available.put_nowait((window, page.slot))
        except Exception as exc:
            window.status = "cleanup_needs_review"
            self.broken = all(w.status == "cleanup_needs_review" for w in self.windows)
            page.checkpoint("cleanup_needs_review", error=str(exc))
            self.event(
                "web.pool_degraded",
                self.checkpoint("degraded", window=window.window, lease=page.tab_token),
            )
            raise
        finally:
            self.active.pop(page.tab_token, None)
            page.pool_window = None
            self.changed.set()
            self.checkpoint("active" if self.active else "idle")

    async def close(self):
        if self.closed:
            return
        if self.active:
            raise RuntimeError("Drain active tab leases before closing the browser pool")
        self.closed = True
        self.changed.set()
        errors = []
        if self.lifetime:
            await self.lifetime.__aexit__(None, None, None)
            self.lifetime = None
        application = "not_started"
        exclusive = None
        if self.windows:
            exclusive = lease(self.workspace / "web/safari.lock", fcntl.LOCK_EX, timeout=0)
            try:
                await exclusive.__aenter__()
            except TimeoutError:
                exclusive = None
                application = "preserved_other_client"
        try:
            for window in self.windows:
                if window.window is None:
                    continue
                if window.status == "cleanup_needs_review":
                    errors.append(f"Window {window.window} ownership changed; preserved")
                    continue
                try:
                    async with window.lock:
                        result = await self.helper.call(
                            "close", *window.args, "quit-if-last" if exclusive else "close"
                        )
                        if result.strip() == "quit":
                            application = "quit"
                        window.status = "closed"
                except Exception as exc:
                    window.status = "cleanup_needs_review"
                    errors.append(str(exc))
            if self.windows and not errors and exclusive and application != "quit":
                application = (await self.helper.call("quit-if-empty")).strip()
        finally:
            if exclusive:
                await exclusive.__aexit__(None, None, None)
        self.event(
            "web.pool_closed",
            self.checkpoint(
                "cleanup_needs_review" if errors else "closed",
                application=application,
                errors=errors,
            ),
        )
        if errors:
            raise RuntimeError("Tab pool cleanup needs review: " + "; ".join(errors))


class TabPage(Safari):
    def __init__(self, pool, operation, settings=None):
        super().__init__(pool.workspace, operation, settings)
        self.pool = pool
        self.native = pool.helper
        self.root = pool.helper.web
        self.directory = self.root / "operations" / operation
        self.pool_window = None
        self.slot = None
        self.tab_token = None
        self.claimed = False
        self.capturing = False
        self.loaded_request = None

    def checkpoint(self, status, **extra):
        return super().checkpoint(
            status, pool=self.pool.identity, tab_slot=self.slot, tab_lease=self.tab_token, **extra
        )

    async def __aenter__(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        self.pool_window, self.slot, self.tab_token = await self.pool.acquire(self.operation)
        self.window = self.pool_window.window
        self.last_url = self.pool_window.idle(self.slot)
        self.checkpoint("owned")
        return self

    async def __aexit__(self, *_):
        if self.pool_window:
            await acknowledged(self.pool.release(self))

    async def state(self):
        result = await self.native.call("state", *self.pool_window.args, self.slot)
        native_url, data = result.split("\n", 1)
        state = json.loads(data)
        state["native_url"] = native_url
        return state

    async def bridge(self, action, *args):
        window = self.pool_window
        if action == "eval":
            return (
                await self.native.call(
                    "eval",
                    *window.args,
                    self.slot,
                    self.tab_token,
                    args[0],
                    "selected" if self.capturing else "background",
                )
            ).strip()
        if action == "url":
            state = await self.state()
            if self.claimed and state["stamp"] != self.tab_token:
                raise NavigationChanged("Tab document identity changed")
            return state["url"]
        if action == "resize":
            return await self.native.call("resize", *window.args, *args)
        raise ValueError("Unsupported tab bridge action: " + action)

    async def _navigate(self, url):
        validate_url(url)
        if self.loaded_request == url and self.claimed:
            # The eval bridge checks the fixed layout and this document's lease.
            state = await self.metrics()
            if state["url"] != self.last_url:
                raise NavigationChanged("Tab navigated after loading")
            return state
        self.navigation_target = url
        # Navigating another fixed background slot does not mutate the selected
        # viewport. Its native ownership checks still run for every operation.
        await acknowledged(
            self.native.call("navigate", *self.pool_window.args, self.slot, self.last_url, url)
        )
        self.checkpoint("navigating", requested_url=url)
        stable_url, stable_since = None, 0
        settle = self.settings.get("settle_seconds", 0.6)
        async with asyncio.timeout(self.settings.get("page_timeout_seconds", 20)):
            while True:
                await asyncio.sleep(0.35)
                try:
                    state = await self.state()
                except RuntimeError as exc:
                    if "The variable stateText is not defined." not in str(exc):
                        raise
                    # Safari can return no JavaScript result during document commit.
                    # This read has no effect to replay; retain the navigation deadline.
                    stable_url = None
                    continue
                if state["stamp"] not in ("", self.tab_token):
                    raise NavigationChanged("Tab lease changed during navigation")
                if (
                    state["url"] == "safari-resource:/ErrorPage.html"
                    and state["native_url"] in (url, navigation_url(url))
                    and state["ready"] == "complete"
                    and not state["stamp"]
                ):
                    raise RuntimeError("Safari navigation failed: browser error page")
                if (
                    state["url"] == state["native_url"]
                    and state["url"] != self.last_url
                    and state["ready"] in ("interactive", "complete")
                    and not google_redirect(state["url"])
                ):
                    if stable_url != state["url"]:
                        stable_url, stable_since = state["url"], time.monotonic()
                    if time.monotonic() - stable_since < settle:
                        continue
                    try:
                        await acknowledged(
                            self.native.call(
                                "claim",
                                *self.pool_window.args,
                                self.slot,
                                state["url"],
                                self.tab_token,
                            )
                        )
                    except RuntimeError as exc:
                        if asyncio.current_task().cancelling():
                            raise asyncio.CancelledError from exc
                        if any(
                            message in str(exc)
                            for message in (
                                "Tab navigated before ownership was recorded",
                                "Tab document has not committed",
                            )
                        ):
                            # Native preconditions rejected the claim before mutation.
                            # Follow the original navigation; never issue it again.
                            stable_url = None
                            continue
                        raise
                    self.last_url = state["url"]
                    self.claimed = True
                    self.loaded_request = url
                    if not self.last_url.startswith(("http://", "https://")):
                        raise RuntimeError("Safari navigation failed: " + self.last_url)
                    self.last = await self.metrics()
                    if self.last["url"] != self.last_url:
                        raise NavigationChanged("Tab changed during load settling")
                    self.checkpoint("loaded", requested_url=url)
                    return self.last
                else:
                    stable_url = None

    async def capture(self, url, destination, **geometry):
        async with self.document_lock:
            started, clock = now(), time.monotonic()
            await self.navigate(url)
            # Full DOM extraction does not need a visible tab. Only viewport
            # mutation and screenshots wait for this window's capture mutex.
            page = await self.evaluate("extract")
            with phase("capture_lock_wait"):
                await self.pool_window.lock.acquire()
            try:
                await self.native.call("select", *self.pool_window.args, self.slot, self.tab_token)
                self.capturing = True
                try:
                    await asyncio.sleep(0.15)
                    state = await self.metrics()
                    if state["url"] != page["url"]:
                        raise NavigationChanged("Tab changed before visible capture")
                    width = geometry.get("width", 512)
                    height = self.viewport_height(geometry.get("height", 2048))
                    requested = (width, height)
                    observed = (state.get("outerWidth"), state.get("outerHeight"))
                    cached = (
                        self.pool_window.capture_request == requested
                        and self.pool_window.capture_observed == observed
                    )
                    if observed != requested and not cached:
                        with phase("resize"):
                            await self.bridge("resize", width, height)
                        state = await self.metrics()
                        if state["url"] != page["url"]:
                            raise NavigationChanged("Tab changed during viewport preparation")
                    self.pool_window.capture_request = requested
                    self.pool_window.capture_observed = (
                        state.get("outerWidth"),
                        state.get("outerHeight"),
                    )
                    with phase("visible_capture"):
                        result = await self._capture(
                            url, destination, page=page, geometry=state, refresh=False, **geometry
                        )
                finally:
                    self.capturing = False
            finally:
                self.pool_window.lock.release()
            # Text refresh is scoped to this leased document and does not need
            # the window's visible-capture mutex. Another tab may render meanwhile.
            try:
                refreshed = await self.evaluate("extract")
                if refreshed["url"] != self.last_url:
                    raise NavigationChanged("Tab changed during final extraction")
                if len(refreshed.get("text", "")) > self.settings.get(
                    "max_source_chars", 2_000_000
                ):
                    raise ValueError("Page text exceeded the source limit after scrolling")
                capture_fields = {
                    k: result[k]
                    for k in ("images", "capture_coverage", "more_below", "error")
                    if k in result
                }
                status = result.get("status", "ok")
                result = {
                    **refreshed,
                    **capture_fields,
                    "status": refreshed["status"] if status == "ok" else status,
                }
                if refreshed["status"] != "ok":
                    result["images"] = []
            except NavigationChanged:
                raise
            except Exception as exc:
                result.update(
                    status="partial",
                    images=[],
                    error="Final DOM refresh failed: " + clean(str(exc)),
                )
            return {
                **result,
                "capture_started_at": started,
                "captured_at": now(),
                "elapsed_seconds": round(time.monotonic() - clock, 3),
                "safari_session": "ordinary signed-in Safari, leased tab in task-owned window; no cookie export",
                "tab_slot": self.slot,
            }

    async def reset(self):
        await acknowledged(self.pool.release(self))
        self.pool_window, self.slot, self.tab_token = await self.pool.acquire(self.operation)
        self.window = self.pool_window.window
        self.last_url = self.pool_window.idle(self.slot)
        self.navigation_target = None
        self.claimed = False
        self.loaded_request = None
