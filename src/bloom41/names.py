"""Operator-configured role labels, separate from stable identities and permissions."""

import json
import re

from .store import uid

DEFAULTS = {"astra": "Astra", "sol": "Sol", "terra": "Terra", "luna": "Luna"}
VARIABLE = re.compile(r"\{\{\s*names\.([a-z_]+)\s*\}\}")


def validate(values):
    if not isinstance(values, dict) or set(values) - DEFAULTS.keys():
        raise ValueError("Role names use only astra, sol, terra and luna keys")
    for value in values.values():
        if (
            not isinstance(value, str)
            or not value.strip()
            or value != value.strip()
            or len(value) > 64
            or not value.isprintable()
            or any(c in value for c in "{}")
        ):
            raise ValueError(
                "Use a printable role name of 1–64 characters without braces or edge whitespace"
            )
    if len({value.casefold() for value in values.values()}) != len(values):
        raise ValueError("Role names must be distinct")
    return dict(values)


def parse(entries):
    values = {}
    for entry in entries or []:
        key, separator, value = entry.partition("=")
        if not separator or key in values:
            raise ValueError("Use each role once as ROLE=NAME")
        values[key] = value
    return validate(values)


class Names:
    def __init__(self, store):
        self.store = store

    def row(self):
        return self.store.latest("persona.names", "workspace")

    def values(self):
        row = self.row()
        return dict(row["data"]["names"] if row else DEFAULTS)

    def render(self, template):
        """Render only explicit name variables in trusted instruction templates."""
        values = self.values()

        def replace(match):
            role = match[1]
            if role not in values:
                raise ValueError("Unknown role-name variable: " + role)
            return values[role]

        return VARIABLE.sub(replace, template)

    def updates(self, items, *, force=False):
        row = self.row()
        if not row:
            return []  # Legacy workspaces gain no implicit naming update.
        note = (
            f"Current role names (configuration #{row['seq']}): "
            + json.dumps(row["data"]["names"], ensure_ascii=False, sort_keys=True)
            + ". These are persona labels, not routing addresses or permissions. "
            "The continuous coordinator's address is astra. Persistent specialists use "
            "their own recorded addresses; a fork's lead/parent is the address in its "
            "assignment. Use the configured names in prose and actual recipient addresses "
            "in message headers. Earlier names in retained history refer to the same roles; "
            "this setting changes names only."
        )
        if not force and any(
            item.get("role") == "developer" and item.get("content") == note for item in items
        ):
            return []
        return [{"role": "developer", "content": note}]


def configure(store, values=None):
    names = Names(store)
    requested = validate({**names.values(), **validate({} if values is None else values)})
    row = names.row()
    if store.events("agent.created"):
        if requested != names.values():
            raise ValueError("Use names --set ROLE=NAME while the workspace is idle")
        return
    if not row or requested != names.values():
        store.event("persona.names", "workspace", {"names": requested}, key=uid("persona-names"))


def set_names(store, values):
    """Update a stopped workspace's labels without altering any frozen work."""
    from .payloads import idle

    with idle(store, action="change role names"):
        names = Names(store)
        requested = validate({**names.values(), **validate(values)})
        if requested != names.values() or not names.row():
            store.event(
                "persona.names", "workspace", {"names": requested}, key=uid("persona-names")
            )
        return Names(store).values()
