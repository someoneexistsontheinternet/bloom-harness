"""Independent model purchases, bounded explicit retries and durable receipts."""

import asyncio
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import base64
import json
import os
from email.utils import parsedate_to_datetime
from pathlib import Path
import time

import httpx

from .store import digest, encoded, uid
from .tokens import count


class ModelFailure(RuntimeError):
    def __init__(self, message, *, uncertain=True, trace=None, code=None, retry_after=None):
        super().__init__(message)
        self.uncertain = uncertain
        self.trace = trace or []
        self.code = code
        self.retry_after = retry_after


OVERLOADS = {"server_is_overloaded", "rate_limit_exceeded", "rate_limit_error"}
READER_REPAIRS = {"reader_repetition", "reader_output_limit", "reader_retry"}


def retry_delay(headers):
    """Honor both provider hint forms; malformed hints use the bounded fallback."""
    values = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    delays = []
    for name, divisor in (("retry-after-ms", 1000), ("retry-after", 1)):
        if name not in values:
            continue
        try:
            delay = float(values[name]) / divisor
        except ValueError:
            try:
                delay = parsedate_to_datetime(values[name]).timestamp() - time.time()
            except (ValueError, TypeError, OverflowError):
                continue
        if 0 <= delay < float("inf"):
            delays.append(delay)
    return max(delays) if delays else None


def provider_failure(event, *, trace=None, headers=None, status=None):
    response = event.get("response") or event
    error = response.get("error") or event
    code = error.get("code")
    if status == 429 and not code:
        code = "rate_limit_exceeded"
    hints = {**dict(headers or {}), **(error.get("headers") or {})}
    return ModelFailure(
        "Provider ended without a complete response: " + str(code or status or event.get("type")),
        uncertain=not (code in OVERLOADS or response.get("status") in ("failed", "incomplete")),
        code=code,
        retry_after=retry_delay(hints),
        trace=trace,
    )


def completion(store, call_id):
    """Resolve a logical call to its actual successful purchase, including after restart."""
    attempts = [call_id] + [r["data"]["id"] for r in store.events("model.retry", call_id)]
    return next(
        (row for ident in reversed(attempts) if (row := store.by_key("model-completed:" + ident))),
        None,
    )


class BudgetExceeded(RuntimeError):
    pass


def final_text(response):
    if response.get("status", "completed") != "completed":
        return ""
    messages = [i for i in response.get("output", []) if i.get("type") == "message"]
    if any(i.get("phase") for i in messages):
        messages = [i for i in messages if i.get("phase") == "final_answer"]
    return "\n\n".join(
        p["text"] for i in messages for p in i.get("content", []) if p.get("type") == "output_text"
    )


def visible(value):
    if isinstance(value, dict):
        return {
            k: visible(v) for k, v in value.items() if k not in ("encrypted_content", "image_url")
        }
    if isinstance(value, list):
        return [visible(v) for v in value]
    return value


class Responses:
    simulated = False

    def __init__(
        self,
        kind="codex",
        *,
        base_url=None,
        timeout=180,
        deadline=900,
        transport=None,
        output_tokens=32768,
        cache_affinity=True,
    ):
        if kind not in ("codex", "openai"):
            raise ValueError("Choose codex or openai")
        self.kind = kind
        self.base = (
            base_url
            or (
                "https://chatgpt.com/backend-api/codex"
                if kind == "codex"
                else "https://api.openai.com/v1"
            )
        ).rstrip("/")
        self.timeout = timeout
        self.deadline = deadline
        self.transport = transport
        self.output_tokens = output_tokens
        self.secrets = []
        self.cache_affinity = cache_affinity
        self._routing = ContextVar("bloom_response_routing", default=None)
        self._clients = {}

    @contextmanager
    def routed(self, routing):
        token = self._routing.set(routing)
        try:
            yield
        finally:
            self._routing.reset(token)

    def client(self, headers):
        # A login/account change must not reuse another principal's cookies or pool.
        key = digest(
            encoded(
                [
                    self.base,
                    headers.get("Authorization"),
                    headers.get("ChatGPT-Account-Id"),
                ]
            )
        )
        client = self._clients.get(key)
        if client is None or client.is_closed:
            client = self._clients[key] = httpx.AsyncClient(
                timeout=self.timeout,
                transport=self.transport,
                limits=httpx.Limits(
                    max_connections=None,
                    max_keepalive_connections=20,
                    keepalive_expiry=60,
                ),
            )
        return client

    async def aclose(self):
        clients, self._clients = self._clients, {}
        await asyncio.gather(*(client.aclose() for client in clients.values()))

    def clean(self, value):
        if isinstance(value, str):
            for secret in self.secrets:
                value = value.replace(secret, "[REDACTED]")
        elif isinstance(value, dict):
            value = {k: self.clean(v) for k, v in value.items()}
        elif isinstance(value, list):
            value = [self.clean(v) for v in value]
        return value

    def headers(self):
        if self.kind == "openai":
            token = os.environ.get("OPENAI_API_KEY")
            if not token:
                raise ModelFailure("OPENAI_API_KEY is not configured", uncertain=False)
            self.secrets = [token]
            return {"Authorization": "Bearer " + token}
        path = Path(os.environ.get("BLOOM_CODEX_AUTH_FILE", "~/.codex/auth.json")).expanduser()
        try:
            tokens = json.loads(path.read_bytes())["tokens"]
            token = tokens["access_token"]
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        except (OSError, ValueError, KeyError, IndexError) as exc:
            raise ModelFailure("A valid existing Codex login is required", uncertain=False) from exc
        self.secrets = [v for v in tokens.values() if isinstance(v, str) and v]
        if claims.get("exp", 0) < time.time() + 60:
            raise ModelFailure("Codex login expired; refresh it with Codex", uncertain=False)
        return {
            "Authorization": "Bearer " + token,
            "ChatGPT-Account-Id": tokens.get("account_id", ""),
            "originator": "bloom_v41",
            "User-Agent": "bloom-v41-experimental/0.1.0",
        }

    def prepare(self, request):
        body = dict(request)
        if self.kind == "codex":
            body.pop(
                "max_output_tokens", None
            )  # Keep the existing Codex wire format; bound locally.
        else:
            body.setdefault("max_output_tokens", self.output_tokens)
        return body

    async def generate_stream(self, request, observe):
        return await self.generate(request, observe=observe)

    async def generate(self, request, *, observe=None):
        headers = self.headers()
        routing = self._routing.get()
        if self.kind == "codex" and routing:
            headers = {
                **headers,
                "session-id": routing["session_id"],
                "thread-id": routing["thread_id"],
            }
        trace = []
        try:
            async with asyncio.timeout(self.deadline):
                client = self.client(headers)
                async with client.stream(
                    "POST",
                    self.base + "/responses",
                    headers={**headers, "Content-Type": "application/json"},
                    content=encoded(request),
                ) as stream:
                    if stream.status_code >= 400:
                        detail = self.clean((await stream.aread()).decode(errors="replace"))
                        try:
                            event = json.loads(detail)
                        except ValueError:
                            event = {"message": detail[:1500]}
                        raise provider_failure(
                            event,
                            headers=stream.headers,
                            status=stream.status_code,
                            trace=[
                                {"type": "http.error", "status": stream.status_code, "body": event}
                            ],
                        )
                    if "application/json" in stream.headers.get("content-type", ""):
                        response = json.loads(await stream.aread())
                        if response.get("status", "completed") != "completed":
                            raise provider_failure(
                                response, trace=[response], headers=stream.headers
                            )
                        if observe:
                            event = {"type": "response.completed", "response": self.clean(response)}
                            trace.append(event)
                            observe(event)
                        return self.clean(response), trace
                    data = []
                    async for line in stream.aiter_lines():
                        if line.startswith("data:"):
                            data.append(line[5:].lstrip())
                        elif not line and data:
                            raw = "\n".join(data)
                            data = []
                            if raw == "[DONE]":
                                continue
                            event = self.clean(json.loads(raw))
                            trace.append(event)
                            if observe:
                                observe(event)
                            if event.get("type") == "response.completed":
                                return event["response"], trace
                            if event.get("type") in (
                                "response.failed",
                                "response.incomplete",
                                "error",
                            ):
                                raise provider_failure(event, trace=trace, headers=stream.headers)
        except ModelFailure as exc:
            if not exc.trace:
                exc.trace = trace
            raise
        except (Exception, asyncio.CancelledError) as exc:
            raise ModelFailure(
                type(exc).__name__ + ": " + self.clean(str(exc)), trace=trace
            ) from exc
        raise ModelFailure("Stream ended without response.completed", trace=trace)


class Models:
    def __init__(self, store, provider):
        self.store = store
        self.provider = provider
        self.inflight = {}
        from .reader_watch import ReaderLimits

        self.reader_limits = ReaderLimits()
        simulated = bool(getattr(provider, "simulated", False))
        if not simulated and store.events("workspace.simulated"):
            raise ValueError("A scripted workspace cannot be opened with a real model provider")
        if simulated and not store.events("workspace.simulated"):
            store.event("workspace.simulated", "workspace", {"simulated": True}, key="simulation")

    async def aclose(self):
        if close := getattr(self.provider, "aclose", None):
            await close()

    def grant(self, calls):
        if calls is not None and (type(calls) is not int or calls < 1):
            raise ValueError("Grant a positive call allowance or explicitly unlimited")
        return self.store.event("budget.granted", "workspace", {"calls": calls}, key=uid("grant"))

    def recover(self):
        """Call only after acquiring the exclusive runner lock."""
        for row in self.store.events("model.started"):
            ident = row["data"]["id"]
            if not self.store.by_key("model-completed:" + ident) and not self.store.by_key(
                "model-failed:" + ident
            ):
                self.store.event(
                    "model.failed",
                    row["subject"],
                    {
                        "id": ident,
                        "uncertain": True,
                        "error": "Previous runner stopped without a terminal response; purchase retained without replay",
                        "trace": self.store.put([]),
                    },
                    key="model-failed:" + ident,
                )

    def allowance(self):
        grants = self.store.events("budget.granted")
        if any(g["data"]["calls"] is None for g in grants):
            return None
        return sum(g["data"]["calls"] for g in grants) - len(self.store.events("model.started"))

    def prepare(self, request, *, purpose="agent", profile=None):
        body = dict(request)
        if purpose == "tool_reader" and profile == "luna":
            body["max_output_tokens"] = self.reader_limits.output_tokens
        return self.provider.prepare(body) if hasattr(self.provider, "prepare") else body

    def completion(self, call_id):
        return completion(self.store, call_id)

    async def call(
        self, actor, request, *, call_id, purpose="agent", profile=None, origin=None, reader=None
    ):
        async with self.inflight.setdefault(call_id, asyncio.Lock()):
            body = self.prepare(request, purpose=purpose, profile=profile)
            started = self.store.by_key("model-started:" + call_id)
            route = started["data"].get("routing") if started else None
            if not started and getattr(self.provider, "cache_affinity", False):
                from .model_sessions import routing

                route = routing(self.store, actor, body)
            if route:
                body = {**body, "prompt_cache_key": route["cache_key"]}
            if started and (
                started["subject"] != actor.scope
                or self.store.json(started["data"]["request"]) != body
            ):
                raise ValueError("Model call identity reused with a different request")
            old = self.completion(call_id)
            if old:
                return self.store.json(old["data"]["response"])
            # Restart never restarts a failed/unknown purchase or an interrupted retry delay.
            if started:
                raise ModelFailure(
                    "This call already has a purchase intent; inspect its receipt before any new attempt"
                )
            guarded = purpose == "tool_reader" and profile == "luna"
            options = dict(reader or {}) if guarded else None
            if guarded:
                options.setdefault("deadline", time.monotonic() + self.reader_limits.total_seconds)
            attempt_id = call_id
            for attempt in range(2):
                try:
                    return await self._call(
                        actor,
                        body,
                        call_id=attempt_id,
                        purpose=purpose,
                        profile=profile,
                        origin=origin,
                        logical_call=call_id,
                        reader=options,
                        routing=route,
                    )
                except ModelFailure as exc:
                    repair = guarded and exc.code in READER_REPAIRS
                    # Only explicit rejections or deliberate bounded stateless-reader repairs.
                    # Unknown disconnects, timeouts, crashes and controller failures never replay.
                    if (
                        attempt
                        or profile == "terra"
                        or purpose not in ("agent", "tool_reader", "compact")
                        or not (exc.code in OVERLOADS or repair)
                    ):
                        raise
                    delay = exc.retry_after if exc.retry_after is not None else (0 if repair else 2)
                    deadline = options.get("deadline", float("inf")) if options else float("inf")
                    cancelled = (
                        options.get("cancelled", lambda: False) if options else lambda: False
                    )
                    if delay > 600 or time.monotonic() + delay + 1 >= deadline or cancelled():
                        self.store.event(
                            "model.retry_skipped",
                            call_id,
                            {
                                "previous": attempt_id,
                                "reason": "Retry hint exceeds remaining budget or job was cancelled",
                                "delay": delay,
                            },
                            key="model-retry-skipped:" + attempt_id,
                        )
                        raise
                    if repair:
                        body = {
                            **body,
                            "input": body.get("input", [])
                            + [
                                {
                                    "role": "developer",
                                    "content": "A previous reader attempt was stopped ("
                                    + exc.code
                                    + "). "
                                    "Return one concise, complete result for the same question and source ranges. "
                                    "Avoid repeated text; preserve material qualifications and the requested format. "
                                    "Do not broaden the investigation.",
                                }
                            ],
                        }
                    previous, attempt_id = (
                        attempt_id,
                        "retry_" + digest(encoded([call_id, attempt + 1]))[:24],
                    )
                    self.store.event(
                        "model.retry",
                        call_id,
                        {
                            "id": attempt_id,
                            "previous": previous,
                            "reason": exc.code,
                            "delay": delay,
                            "request": self.store.put_payload(body),
                            "previous_uncertain": exc.uncertain,
                        },
                        key="model-retry:" + attempt_id,
                    )
                    until = time.monotonic() + delay
                    while time.monotonic() < until:
                        if cancelled():
                            raise ModelFailure(
                                "Reader cancelled during retry backoff",
                                uncertain=False,
                                code="reader_cancelled",
                            )
                        await asyncio.sleep(min(1, until - time.monotonic()))
                    if cancelled():
                        raise ModelFailure(
                            "Reader cancelled before retry",
                            uncertain=False,
                            code="reader_cancelled",
                        )

    async def _call(
        self,
        actor,
        body,
        *,
        call_id,
        purpose,
        profile,
        origin,
        logical_call,
        reader,
        routing=None,
    ):
        started = self.store.by_key("model-started:" + call_id)
        if started and (
            started["subject"] != actor.scope or self.store.json(started["data"]["request"]) != body
        ):
            raise ValueError("Model call identity reused with a different request")
        old = self.store.by_key("model-completed:" + call_id)
        if old:
            return self.store.json(old["data"]["response"])
        if self.store.by_key("model-started:" + call_id):
            raise ModelFailure(
                "This call already has a purchase intent; inspect its receipt before any new attempt"
            )
        estimate = count(encoded(visible(body)).decode())
        if estimate > 1_000_000 - 32768:
            raise ValueError("Request exceeds the configured 1M window; originals retained")
        # No await separates the allowance check from the durable purchase intent.
        # Independent calls can overlap without overspending the single runner's budget.
        allowance = self.allowance()
        if allowance is not None and allowance <= 0:
            raise BudgetExceeded("No model call allowance remains")
        self.store.event(
            "model.started",
            actor.scope,
            {
                "id": call_id,
                "logical_call": logical_call,
                "agent": actor.agent,
                "branch": actor.branch,
                "purpose": purpose,
                "profile": profile,
                "origin": origin,
                "input_estimate": estimate,
                "request": self.store.put_payload(body),
                **({"routing": routing} if routing else {}),
                **({"reader_limits": vars(self.reader_limits)} if reader is not None else {}),
            },
            key="model-started:" + call_id,
        )
        try:
            with (
                self.provider.routed(routing) if hasattr(self.provider, "routed") else nullcontext()
            ):
                if reader is not None:
                    from .reader_watch import ReaderWatch

                    watch = ReaderWatch(
                        self.store, actor, call_id, logical_call, self.reader_limits, **reader
                    )
                    response, trace = await watch.run(self.provider, body)
                else:
                    response, trace = await self.provider.generate(body)
            if response.get("status", "completed") != "completed":
                raise ModelFailure("Incomplete response", trace=trace, uncertain=False)
            self.store.event(
                "model.completed",
                actor.scope,
                {
                    "id": call_id,
                    "response": self.store.put_payload(response),
                    "trace": self.store.put_payload(trace),
                    "usage": response.get("usage"),
                    "profile": profile,
                    "origin": origin,
                },
                key="model-completed:" + call_id,
            )
            return response
        except (Exception, asyncio.CancelledError) as exc:
            cleaner = getattr(self.provider, "clean", lambda value: value)
            self.store.event(
                "model.failed",
                actor.scope,
                {
                    "id": call_id,
                    "error": cleaner(type(exc).__name__ + ": " + str(exc)),
                    "uncertain": getattr(exc, "uncertain", True),
                    "code": getattr(exc, "code", None),
                    "retry_after": getattr(exc, "retry_after", None),
                    "trace": self.store.put_payload(cleaner(getattr(exc, "trace", []))),
                },
                key="model-failed:" + call_id,
            )
            raise
