"""Durable asynchronous tool processes and a job-scoped capability broker."""

import asyncio
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import signal
import sys
import time
from datetime import datetime

import jsonschema

from .agents import Actor, Agents
from .store import atomic, encoded, identifier, now, uid
from .tool import definition, message_arguments
from .outbox import Outbox


TERMINAL = {"completed", "failed", "cancelled", "uncertain"}


def sandbox_profile(read_paths, write_paths):
    quoted = lambda p: json.dumps(str(Path(p).resolve()))
    reads = " ".join("(subpath " + quoted(p) + ")" for p in read_paths)
    writes = " ".join("(subpath " + quoted(p) + ")" for p in write_paths)
    return f"""(version 1)
(deny default)
(import "system.sb")
(allow process-exec process-fork sysctl-read mach-lookup)
(allow signal (target same-sandbox))
(allow file-read-metadata)
(allow file-read* file-map-executable {reads})
(allow file-write* {writes} (literal "/dev/null") (literal "/dev/tty"))
(allow network-outbound)
"""


class Jobs:
    def __init__(self, store, handlers=None, *, trusted_tools=False, limit=4, timeout=900):
        self.store = store
        self.agents = Agents(store)
        self.handlers = handlers or {}
        self.trusted_tools = trusted_tools
        self.limit = limit
        self.timeout = timeout
        self.address = None
        self.server = None
        self.running = {}
        self.secret = (store.control / "master.key").read_bytes()
        self.lock = None
        self.connections = set()
        self.external_waits = {}
        self.pending_effects = {}
        self.admit = None
        self.cancel_services = None

    def get(self, job):
        row = self.store.latest("job.state", job)
        if not row:
            raise ValueError("Unknown job")
        return row["data"]

    def states(self):
        return self.store.current("job.state")

    def state(self, job, status, **extra):
        old = self.get(job)
        data = {**old, **extra, "status": status}
        if data == old:
            return data
        row = self.store.event("job.state", job, data, key=f"job-state:{job}:{uid('revision')}")
        atomic(self.directory(job) / "status.json", encoded(data))
        if status in TERMINAL:
            Outbox(self.store).materialize(job)
        return row["data"]

    def directory(self, job):
        record = self.get(job)
        return self.store.root / "workspace/jobs" / self.actor(record).scope / identifier(job)

    def token(self, job):
        return hmac.new(self.secret, job.encode(), hashlib.sha256).hexdigest()

    def actor(self, job):
        return Actor(job["agent"], job.get("branch"))

    def submit(
        self,
        actor,
        name,
        arguments,
        *,
        job_id=None,
        turn=None,
        wake=True,
        parent=None,
        frozen=None,
        batch=None,
    ):
        identifier(name)
        identity = self.agents.get(actor)
        if not self.agents.tool_allowed(actor, name):
            raise PermissionError(
                "Task reviewers may inspect evidence and report, not execute work"
            )
        branch = self.store.latest("branch.created", actor.branch) if actor.branch else None
        if (
            branch
            and (branch["data"].get("review_id") or branch["data"].get("consultation_id"))
            and name == "send_message"
        ):
            recipient = arguments.get("recipient")
            if (
                not isinstance(recipient, str)
                or recipient.casefold() != branch["data"]["parent_scope"].casefold()
            ):
                raise PermissionError("A task review reports only to its current owner")
        if name == "create_agent" and actor != Actor("astra"):
            raise PermissionError("Only the continuous coordinator may create persistent agents")
        if (
            name == "fork_self"
            and not self.agents.can_fork(actor)
            and not (arguments.get("checkpoint_turn") and self.agents.can_audit(actor))
        ):
            raise PermissionError("This identity cannot create forks under its delegation policy")
        if identity["role"] in ("terra", "luna") and name in (
            "bash",
            "edit_file",
            "fork_self",
            "create_agent",
        ):
            raise PermissionError("Context readers cannot perform substantive work")
        job_id = identifier(job_id or uid("job"))
        existing = self.store.latest("job.state", job_id)
        if existing:
            old = existing["data"]
            if name == "send_message":
                arguments = message_arguments(arguments, old["schema"])
            if (
                old["agent"],
                old.get("branch"),
                old["name"],
                old["arguments"],
                old.get("batch"),
            ) != (
                actor.agent,
                actor.branch,
                name,
                arguments,
                batch,
            ):
                raise ValueError("Job identity was reused for a different invocation")
            return old
        if batch is not None:
            envelope = self.get(batch)
            if (
                self.actor(envelope) != actor
                or envelope["turn"] != turn
                or envelope["name"] != "explain_self"
            ):
                raise PermissionError("Batch envelope belongs to another decision")
        path = self.agents.path(actor) / "tools" / (name + ".py")
        if path.is_symlink() or not path.resolve().is_relative_to(
            self.agents.path(actor).resolve()
        ):
            raise PermissionError("Tool source escapes this agent's directory")
        meta = frozen or definition(path)
        if meta["name"] != name:
            raise ValueError("Frozen tool name differs from invocation")
        if name == "send_message":
            arguments = message_arguments(arguments, meta["schema"])
        jsonschema.validate(arguments, meta["schema"]["parameters"])
        source = meta.get("source") or self.store.put(path.read_bytes(), "text/x-python")
        data = {
            "id": job_id,
            "agent": actor.agent,
            "branch": actor.branch,
            "name": name,
            "arguments": arguments,
            "source": source,
            "schema": meta["schema"],
            "interactive": meta.get("interactive", False),
            "status": "prepared",
            "turn": turn,
            "wake": wake,
            "parent": parent,
            **({"named_priorities": True} if meta.get("named_priorities") else {}),
            **({"batch": batch} if batch is not None else {}),
        }
        self.store.event("job.state", job_id, data, key="job:" + job_id)
        directory = self.directory(job_id)
        directory.mkdir(parents=True, exist_ok=True)
        atomic(directory / "tool.py", self.store.read(source))
        atomic(directory / "request.json", encoded(data))
        return data

    async def start(self):
        self.lock = (self.store.control / "runtime.lock").open("a+")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            self.lock = None
            raise RuntimeError("A runner already owns this workspace") from None
        from .tool_sync import pending

        if pending(self.store):
            self.lock.close()
            self.lock = None
            raise RuntimeError("Resume the interrupted tools sync before starting the runner")
        self.server = await asyncio.start_server(
            self._connection, "127.0.0.1", 0, limit=128 * 1024 * 1024
        )
        self.address = list(self.server.sockets[0].getsockname()[:2])
        atomic(
            self.store.control / "broker.json",
            encoded({"address": self.address, "pid": os.getpid()}),
        )
        for job in self.states():
            if job["status"] in ("running", "launching", "cancelling"):
                self.state(
                    job["id"],
                    "uncertain",
                    error="Previous executor stopped before a terminal receipt; inspect before retry",
                )

    async def _connection(self, reader, writer):
        connection = asyncio.current_task()
        self.connections.add(connection)
        token = ""
        try:
            packet = json.loads(await asyncio.wait_for(reader.readline(), 30))
            job = self.get(packet["job"])
            token = self.token(job["id"])
            if not hmac.compare_digest(str(packet.get("token", "")), token):
                raise PermissionError("Invalid execution credential")
            closing = (
                packet["action"] in ("finish", "finish_child")
                and packet.get("arguments", {}).get("cancelled") is True
            )
            cancelling = self.cancellation_requested(job)
            if job["status"] not in ("running", "launching") and not (closing and cancelling):
                raise PermissionError("Execution credential is no longer active")
            if cancelling and not closing:
                raise PermissionError(
                    "Cancellation requested; only terminal acknowledgement is allowed"
                )

            async def emit(value):
                try:
                    writer.write(encoded({"event": self.clean(value)}) + b"\n")
                    await writer.drain()
                except (ConnectionError, BrokenPipeError):
                    pass  # Accepted service work still settles its durable receipts.

            streaming = packet.get("stream", False)
            if streaming and packet["action"] != "service":
                raise PermissionError("Only a configured service can stream events")
            value = await self.api(
                job, packet["action"], packet.get("arguments", {}), emit=emit if streaming else None
            )
            response = {"value": value}
        except asyncio.CancelledError:
            writer.close()
            self.connections.discard(connection)
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            raise
        except Exception as exc:
            response = {
                "error": type(exc).__name__ + ": " + str(exc).replace(token, "[REDACTED]")
                if token
                else type(exc).__name__ + ": " + str(exc)
            }
        try:
            writer.write(encoded(response) + b"\n")
            await writer.drain()
        except (ConnectionError, BrokenPipeError):
            pass  # Accepted work keeps its receipts even if the worker has stopped.
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            self.connections.discard(connection)

    async def api(self, job, action, arguments, *, emit=None):
        if action in ("finish", "finish_child"):
            if action == "finish_child" and not job.get("parent"):
                raise PermissionError("Not a child invocation")
            if arguments.get("cancelled") is True:
                if not self.cancellation_requested(job):
                    raise PermissionError("No cancellation intent exists")
                return self.acknowledge_cancellation(job["id"])
            if "error" in arguments:
                return self.state(job["id"], "failed", error=self.clean(arguments["error"]))
            value = self.clean(arguments.get("value"))
            return self.state(job["id"], "completed", result=self.store.put(value))
        if action == "prepare_child":
            if self.admit and not self.admit(job):
                raise PermissionError("New owner input superseded this unstarted child action")
            ordinal = arguments["ordinal"]
            if type(ordinal) is not int or ordinal < 1:
                raise ValueError("Invalid child ordinal")
            child = self.submit(
                self.actor(job),
                arguments["name"],
                arguments["arguments"],
                job_id=job["id"] + "_c" + str(ordinal),
                turn=job["turn"],
                wake=False,
                parent=job["id"],
            )
            if child["status"] == "completed":
                return {"result": self.store.json(child["result"])}
            if child["status"] != "prepared":
                raise RuntimeError("Child invocation already started; inspect its receipt")
            self.state(child["id"], "running", executor=job["id"])
            return {
                "job": child["id"],
                "token": self.token(child["id"]),
                "script": str(self.directory(child["id"]) / "tool.py"),
                "arguments": child["arguments"],
            }
        if action in ("result", "cancel"):
            target = self.get(arguments["job_id"])
            if self.actor(target) != self.actor(job):
                raise PermissionError("Job belongs to another execution identity")
            if action == "cancel":
                return await self.cancel(
                    target["id"],
                    reason=self.clean(str(arguments.get("reason") or "Cancellation requested")),
                )
            if target["id"] == job["id"]:
                raise ValueError("A job cannot wait for its own completion")
            if arguments.get("wait"):
                seen, cursor = {job["id"]}, target
                while cursor["status"] not in TERMINAL:
                    if cursor["id"] in seen:
                        raise ValueError("Cyclic tool dependency; no useful result can wake it")
                    seen.add(cursor["id"])
                    if not cursor.get("waiting_on"):
                        break
                    cursor = self.get(cursor["waiting_on"])
                self.state(
                    job["id"],
                    job["status"],
                    waiting_on=target["id"] if target["status"] not in TERMINAL else None,
                )
            return {
                "id": target["id"],
                "status": target["status"],
                "output": self.store.json(target["result"]) if target.get("result") else None,
                "error": target.get("error"),
            }
        handler = self.handlers.get(action)
        if handler is None:
            raise PermissionError("API capability is not available: " + action)
        if action not in ("model", "service", "recall_memory"):
            return await handler(self.actor(job), job, arguments)
        # Nested tools run inside their root executor. A remote wait releases
        # that executor's local launch budget, without adding a model slot gate.
        root = job
        while root.get("parent"):
            root = self.get(root["parent"])
        ident = root["id"]
        self.external_waits[ident] = self.external_waits.get(ident, 0) + 1
        self.pending_effects[job["id"]] = self.pending_effects.get(job["id"], 0) + 1
        try:
            if action == "service" and emit is not None:
                return await handler(self.actor(job), job, arguments, emit=emit)
            return await handler(self.actor(job), job, arguments)
        finally:
            remaining = self.external_waits[ident] - 1
            if remaining:
                self.external_waits[ident] = remaining
            else:
                del self.external_waits[ident]
            self.pending_effects[job["id"]] -= 1
            if not self.pending_effects[job["id"]]:
                del self.pending_effects[job["id"]]
            self.reconcile_cancellations()

    def cancellation_requested(self, job):
        return bool(self.cancellation_reason(job))

    def remaining_seconds(self, job):
        while job.get("parent"):
            job = self.get(job["parent"])
        if not self.timeout or not job.get("launched_at"):
            return None
        return self.timeout - (time.time() - datetime.fromisoformat(job["launched_at"]).timestamp())

    def cancellation_reason(self, job):
        while True:
            current = self.get(job["id"])
            if current.get("cancellation_reason"):
                return current["cancellation_reason"]
            if not current.get("parent"):
                return None
            job = self.get(current["parent"])

    def effect_scope(self, job_id):
        states = self.states()
        owned = {job_id}
        while True:
            children = {j["id"] for j in states if j.get("parent") in owned}
            if children <= owned:
                break
            owned.update(children)
        return owned

    def active_effects(self, job_id):
        return any(self.pending_effects.get(ident) for ident in self.effect_scope(job_id))

    def unsettled_effects(self, job_id):
        owned = self.effect_scope(job_id)
        if any(self.pending_effects.get(ident) for ident in owned):
            return True
        for row in self.store.events("reader.planned"):
            if row["data"]["job"] not in owned:
                continue
            root = row["data"]["call"]
            attempts = [root] + [r["data"]["id"] for r in self.store.events("model.retry", root)]
            for call in attempts:
                if self.store.by_key("model-started:" + call) and not self.store.by_key(
                    "model-completed:" + call
                ):
                    failed = self.store.by_key("model-failed:" + call)
                    if not failed or failed["data"].get("uncertain", True):
                        return True
        for row in self.store.events("service.started"):
            if row["data"]["job"] in owned and not self.store.by_key(
                row["key"].removesuffix(":started") + ":completed"
            ):
                return True
        return False

    def acknowledge_cancellation(self, job_id, *, inherited=False):
        job = self.get(job_id)
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
        uncertain = self.unsettled_effects(job_id)
        reason = self.cancellation_reason(job) or "Cancellation requested"
        awaiting_exit = not job.get("parent") and job_id in self.running
        return self.state(
            job_id,
            "cancelling" if awaiting_exit else "uncertain" if uncertain else "cancelled",
            cancellation_acknowledged=True,
            inherited_cancellation_ack=inherited,
            cancellation_reason=reason,
            error="Cancellation acknowledged; accepted model/service work remains unsettled"
            if uncertain
            else reason,
            reason="Acknowledged cancellation; prior effects are retained, never replayed",
        )

    def reconcile_cancellations(self):
        for job in self.states():
            if (
                job["status"] == "uncertain"
                and job.get("cancellation_acknowledged")
                and not self.unsettled_effects(job["id"])
            ):
                self.state(
                    job["id"],
                    "cancelled",
                    error=job.get("cancellation_reason"),
                    reason="Acknowledged cancellation; accepted work now has terminal receipts",
                )

    def clean(self, value):
        # No await occurs during this walk. One snapshot covers every string in
        # the value; rebuilding all job history per leaf blocks the broker loop.
        tokens = None

        def visit(item):
            nonlocal tokens
            if isinstance(item, str):
                if not item:
                    return item
                if tokens is None:
                    tokens = [self.token(state["id"]) for state in self.states()]
                for token in tokens:
                    item = item.replace(token, "[REDACTED]")
                return item
            if isinstance(item, dict):
                return {k: visit(v) for k, v in item.items()}
            if isinstance(item, list):
                return [visit(v) for v in item]
            return item

        return visit(value)

    async def launch(self, job):
        actor = self.actor(job)
        root = self.agents.path(actor)
        temporary = root / "work/.tmp"
        temporary.mkdir(exist_ok=True)
        (root / "scratch").mkdir(exist_ok=True)
        code_root = Path(__file__).resolve().parents[2]
        python_paths = [Path(__file__).resolve().parent.parent, code_root / "lib"]
        script = self.directory(job["id"]) / "tool.py"
        if not script.exists():
            atomic(script, self.store.read(job["source"]))
        read_paths = [
            "/System",
            "/usr",
            "/bin",
            "/sbin",
            "/dev",
            "/opt/homebrew",
            sys.base_prefix,
            Path(sys.prefix),
            *python_paths,
            root,
            self.directory(job["id"]).parent,
        ]
        read_paths.extend(self.agents.read_roots(actor))
        write_paths = (
            [root / "work", root / "tools", root / "scratch"]
            if self.agents.get(actor)["role"] in ("astra", "sol")
            else [temporary, root / "scratch"]
        )
        profile = sandbox_profile(read_paths, write_paths)
        command = [sys.executable, "-m", "bloom41.worker"]
        if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
            command = ["/usr/bin/sandbox-exec", "-p", profile, *command]
        elif not self.trusted_tools:
            self.state(
                job["id"],
                "failed",
                error="No OS tool sandbox available; use explicit trusted-tools mode only for trusted scripts",
            )
            return
        pipe_read, pipe_write = os.pipe()
        spec = {
            "actor": actor.agent,
            "scope": actor.scope,
            "agent_root": str(root),
            "job": job["id"],
            "address": self.address,
            "token": self.token(job["id"]),
            "script": str(script),
            "arguments": job["arguments"],
            "read_roots": [str(p) for p in self.agents.read_roots(actor)],
            "shared_root": str(self.store.root / "workspace/shared"),
            "memory_root": str(self.agents.path(actor.agent) / "memory"),
        }
        env = {
            "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "en_US.UTF-8",
            "TMPDIR": str(temporary),
            "BLOOM_SCRATCH": str(root / "scratch"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join(map(str, python_paths)),
        }
        self.state(job["id"], "launching")
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                str(pipe_read),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=root / "work",
                env=env,
                pass_fds=(pipe_read,),
                start_new_session=True,
            )
            os.close(pipe_read)
            stamp = await self.process_stamp(proc.pid)
            self.state(job["id"], "running", pid=proc.pid, process_stamp=stamp, launched_at=now())
            self.running[job["id"]] = (
                proc,
                asyncio.create_task(self.finish_process(job["id"], proc)),
            )
            with os.fdopen(pipe_write, "wb") as stream:
                stream.write(encoded(spec))
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(pipe_read)
            with contextlib.suppress(OSError):
                os.close(pipe_write)
            if self.get(job["id"])["status"] == "launching":
                self.state(
                    job["id"],
                    "uncertain",
                    error="Process launch interrupted; inspect receipts before retry",
                )
            raise

    @staticmethod
    async def process_stamp(pid):
        proc = await asyncio.create_subprocess_exec(
            "/bin/ps", "-p", str(pid), "-o", "lstart=", stdout=asyncio.subprocess.PIPE
        )
        out, _ = await proc.communicate()
        return out.decode().strip()

    async def finish_process(self, job_id, proc):
        output, _ = await proc.communicate()
        cleaned = self.clean(output.decode(errors="replace"))
        atomic(self.directory(job_id) / "process.log", cleaned.encode())
        job = self.get(job_id)
        if job["status"] == "cancelling":
            self.state(
                job_id,
                "uncertain" if self.unsettled_effects(job_id) else "cancelled",
                error=job["cancellation_reason"],
                reason="Owned process stopped",
                exit_code=proc.returncode,
            )
        elif job["status"] not in TERMINAL:
            self.state(
                job_id,
                "failed" if proc.returncode else "uncertain",
                error="Executor exited without a result receipt",
                exit_code=proc.returncode,
            )
        else:
            self.state(job_id, job["status"], exit_code=proc.returncode)
        pending = {job_id}
        while pending:
            children = [
                j
                for j in self.states()
                if j.get("parent") in pending and j["status"] not in TERMINAL
            ]
            pending = {j["id"] for j in children}
            for child in children:
                if job.get("cancellation_acknowledged"):
                    self.acknowledge_cancellation(child["id"], inherited=True)
                else:
                    self.state(
                        child["id"],
                        "uncertain",
                        error="Parent executor stopped before the child result receipt",
                    )

    async def pump(self):
        for ident, (_, task) in list(self.running.items()):
            if task.done():
                await task
                del self.running[ident]
            elif (
                self.timeout
                and time.time() - datetime.fromisoformat(self.get(ident)["launched_at"]).timestamp()
                > self.timeout
            ):
                await self.cancel(ident, reason="Tool execution deadline expired")
        # Keep one of the existing slots available for short interactive tools.
        # The declaration comes from frozen tool source, not model arguments, and
        # changes scheduling only: it grants no additional API authority.
        for job in sorted(self.states(), key=lambda j: not j.get("interactive", False)):
            if job["status"] != "prepared" or job.get("parent"):
                continue
            executing = [
                self.get(ident) for ident in self.running if not self.external_waits.get(ident)
            ]
            occupied = sum(not j.get("waiting_on") for j in executing)
            if occupied >= self.limit:
                break
            background = sum(
                not j.get("waiting_on") and not j.get("interactive", False) for j in executing
            )
            if not job.get("interactive", False) and background >= max(1, self.limit - 1):
                continue
            self.store.sync()
            if self.admit:
                allowed = self.admit(job)
                if allowed is False:
                    self.state(job["id"], "cancelled", reason="Superseded by newer owner input")
                    continue
                if allowed is None:
                    continue
            await self.launch(job)

    async def cancel(self, job_id, *, reason="Cancellation requested"):
        job = self.get(job_id)
        if job["status"] in TERMINAL:
            return {"status": job["status"]}
        if job.get("parent"):
            # Children share one isolated executor. Stopping one stops that executor,
            # with explicit terminal/uncertain receipts for its siblings.
            return await self.cancel(job["parent"], reason=reason)
        if job["status"] == "prepared":
            self.state(job_id, "cancelled", reason="Cancelled before execution", error=reason)
        elif job_id in self.running:
            proc, task = self.running[job_id]
            if job["status"] == "cancelling":
                await asyncio.shield(task)
                return {"status": self.get(job_id)["status"]}
            stamp = await self.process_stamp(proc.pid) if proc.returncode is None else None
            if self.get(job_id)["status"] in TERMINAL:
                return {"status": self.get(job_id)["status"]}
            if proc.returncode is None:
                if stamp != job.get("process_stamp"):
                    self.state(
                        job_id, "uncertain", error="Executor identity changed; no signal sent"
                    )
                    return {"status": "uncertain"}
                # Record intent before signalling. The process watcher must not
                # publish a transient failure while cancellation awaits its exit.
                self.state(job_id, "cancelling", cancellation_reason=reason)
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                if self.cancel_services:
                    await self.cancel_services(self.effect_scope(job_id))
                try:
                    await asyncio.wait_for(asyncio.shield(task), 3)
                except TimeoutError:
                    if proc.returncode is None and await self.process_stamp(proc.pid) == job.get(
                        "process_stamp"
                    ):
                        os.killpg(proc.pid, signal.SIGKILL)
                    await task
            await task
        else:
            raise RuntimeError("Unknown process ownership; inspect instead of signalling")
        return {"status": self.get(job_id)["status"]}

    async def close(self):
        for ident in list(self.running):
            proc, task = self.running[ident]
            if self.get(ident)["status"] not in TERMINAL:
                await self.cancel(ident)
            else:
                try:
                    await asyncio.wait_for(asyncio.shield(task), 3)
                except TimeoutError:
                    job = self.get(ident)
                    if proc.returncode is None and await self.process_stamp(proc.pid) == job.get(
                        "process_stamp"
                    ):
                        os.killpg(proc.pid, signal.SIGTERM)
                    await task
        if self.server:
            self.server.close()
        connections = list(self.connections)
        for task in connections:
            task.cancel()
        await asyncio.gather(*connections, return_exceptions=True)
        if self.server:
            await self.server.wait_closed()
        (self.store.control / "broker.json").unlink(missing_ok=True)
        if self.lock:
            self.lock.close()
            self.lock = None
