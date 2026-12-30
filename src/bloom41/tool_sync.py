"""Explicit idle upgrades, preserving customized tools and historical contracts."""

import json
from pathlib import Path

from .agents import Actor, Agents, BASE_TOOLS, CONTEXT_TOOLS, resource_directory
from .context import Context
from .payloads import idle
from .store import atomic, digest, uid
from .names import Names


def pending(store):
    return [
        row
        for row in store.events("tools.sync_started")
        if not store.by_key("tools-sync-completed:" + row["subject"])
    ]


def known_versions():
    path = Path(__file__).with_name("data") / "bundled-history.json"
    return json.loads(path.read_text())["files"]


def check_idle(store):
    store.sync()
    if any(
        t.get("status") in ("prepared", "responded", "blocked") for t in store.current("turn.state")
    ):
        raise RuntimeError(
            "Resolve prepared/blocked turns before tools sync; their contracts are frozen"
        )
    if any(
        j["status"] not in ("completed", "failed", "cancelled") for j in store.current("job.state")
    ):
        raise RuntimeError("Settle outstanding tool jobs before tools sync")
    for row in store.events("model.started"):
        ident = row["data"]["id"]
        if not store.by_key("model-completed:" + ident) and not store.by_key(
            "model-failed:" + ident
        ):
            raise RuntimeError(
                "Settle interrupted model receipts before tools sync; no purchase was replayed"
            )


def plan(store, owner=None, *, update_instructions=False):
    agents, context = Agents(store), Context(store)
    versions = known_versions()
    identities = [agents.get(owner)] if owner else agents.all()
    changes, preserved = [], []
    for identity in identities:
        actor = Actor(identity["id"])
        root = agents.path(actor)
        names = CONTEXT_TOOLS if identity["role"] in ("terra", "luna") else BASE_TOOLS
        if actor == Actor("astra"):
            names = [*names, "create_agent"]
        candidates = [
            (
                "tools/" + n + ".py",
                "tools/bundled/" + n + ".py",
                resource_directory("bundled") / (n + ".py"),
            )
            for n in names
        ]
        if update_instructions:
            role = identity["role"] + ".md"
            candidates.append(
                ("instructions.md", "profiles/" + role, resource_directory("profiles") / role)
            )
        seeded = store.by_key("tools-seeded:" + actor.scope)
        for relative, canonical, source in candidates:
            target = root / relative
            if not source.is_file():
                continue
            if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
                preserved.append(
                    {"owner": actor.scope, "path": relative, "reason": "symlink or external path"}
                )
                continue
            new = source.read_bytes()
            old = target.read_bytes() if target.exists() else None
            before, after = digest(old) if old is not None else None, digest(new)
            if before == after:
                continue
            known = set(versions.get(canonical, []))
            if relative.startswith("tools/") and seeded:
                trusted = seeded["data"].get("bundled", {}).get(target.stem)
                if trusted:
                    known.add(trusted)
            if old is not None and before not in known:
                preserved.append(
                    {"owner": actor.scope, "path": relative, "reason": "customized; unchanged"}
                )
                continue
            change = {
                "owner": actor.scope,
                "path": relative,
                "previous": store.put(old) if old is not None else None,
                "source": store.put(new),
            }
            snapshot = store.latest("context.snapshot", actor.scope)
            if relative == "instructions.md" and snapshot:
                readings, activity = set(), {}
                items = context.history(actor, readings=readings, activity=activity)
                items += context.memory_updates(actor, items)
                items += context.outbox.updates(actor, items, after=0)
                history = store.latest("history.appended", actor.scope)
                change["snapshot"] = {
                    **snapshot["data"],
                    "prefix": store.put_payload(items),
                    "instructions": Names(store).render(new.decode()),
                    "through": history["seq"] if history else snapshot["data"]["through"],
                    "readings": sorted(readings),
                    "activity": activity,
                    "mode": "contract_updated",
                    "replaced_snapshot": snapshot["key"],
                }
            changes.append(change)
    return {
        "owner": owner,
        "update_instructions": update_instructions,
        "changes": changes,
        "preserved": preserved,
    }


def apply(store, row):
    agents, ident, data = Agents(store), row["subject"], row["data"]
    results = []
    for number, change in enumerate(data["changes"]):
        key = f"tools-sync-file:{ident}:{number}"
        done = store.by_key(key)
        if done:
            results.append(done["data"])
            continue
        root = agents.path(change["owner"])
        path = root / change["path"]
        before = (change.get("previous") or {}).get("sha256")
        after = change["source"]["sha256"]
        result = {"owner": change["owner"], "path": change["path"]}
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            result.update(status="preserved", reason="path changed after planning")
        else:
            current = digest(path.read_bytes()) if path.exists() else None
            if current not in (before, after):
                result.update(status="preserved", reason="modified after planning")
            else:
                snapshot = change.get("snapshot")
                adoption_key = f"tools-sync-contract:{ident}:{change['owner']}"
                if snapshot and not store.by_key(adoption_key):
                    current_snapshot = store.latest("context.snapshot", change["owner"])
                    if current_snapshot["key"] != snapshot["replaced_snapshot"]:
                        raise RuntimeError(
                            "Context generation changed during idle sync; inspect before recovery"
                        )
                if current != after:
                    atomic(path, store.read(change["source"]))
                if snapshot:
                    store.event("context.snapshot", change["owner"], snapshot, key=adoption_key)
                result.update(status="updated", previous=before, current=after)
        store.event("tools.sync_file", ident, result, key=key)
        results.append(result)
    result = {"id": ident, "files": results, "preserved": data["preserved"]}
    if any(
        r["owner"] == "astra" and r["path"] == "instructions.md" and r["status"] == "updated"
        for r in results
    ):
        store.event(
            "answer.continuation_policy",
            "astra",
            {"contract_sync": ident},
            key="inquiry-contract:" + ident,
        )
        store.event(
            "answer.review_updates_policy",
            "astra",
            {"contract_sync": ident},
            key="answer-updates-contract:" + ident,
        )
    store.event("tools.sync_completed", ident, result, key="tools-sync-completed:" + ident)
    return result


def sync_tools(store, owner=None, *, update_instructions=False, dry_run=False):
    with idle(store, action="tools sync"):
        check_idle(store)
        unfinished = pending(store)
        if unfinished:
            row = unfinished[0]
            if (row["data"]["owner"], row["data"]["update_instructions"]) != (
                owner,
                update_instructions,
            ):
                raise RuntimeError(
                    "An interrupted tools sync must first resume with its original options"
                )
            return {"pending": row["data"]} if dry_run else apply(store, row)
        data = plan(store, owner, update_instructions=update_instructions)
        if dry_run:
            return data
        if not data["changes"]:
            return {"files": [], "preserved": data["preserved"]}
        ident = uid("tools-sync")
        row = store.event("tools.sync_started", ident, data, key="tools-sync-started:" + ident)
        return apply(store, row)
