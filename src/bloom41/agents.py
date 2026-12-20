"""Persistent owners and temporary branches share one authenticated identity model."""

from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
import secrets
import shutil

from .store import atomic, encoded, identifier


# Current default. Historical recordings retain their frozen runtime source.
DELEGATION_POLICY = "flat"


PROFILES = {
    "astra": {"model": "gpt-6-astra", "effort": "max", "window": 1_000_000},
    "sol": {"model": "gpt-6.1-sol", "effort": "xhigh", "window": 1_000_000},
    "terra": {"model": "gpt-6.1-terra", "effort": "medium", "window": 1_000_000},
    "luna": {"model": "gpt-6-luna", "effort": "medium", "window": 1_000_000},
}
BASE_TOOLS = [
    "explain_self",
    "read_file",
    "edit_file",
    "bash",
    "find",
    "search",
    "browser_pages",
    "extract",
    "read_result",
    "fork_self",
    "send_message",
    "cancel_job",
]
CONTEXT_TOOLS = [
    "explain_self",
    "read_file",
    "read_result",
    "find",
    "search",
    "browser_pages",
    "extract",
    "send_message",
    "cancel_job",
]


def resource_directory(name):
    checkout = Path(__file__).resolve().parents[2]
    local = checkout / ("tools/bundled" if name == "bundled" else name)
    return local if local.exists() else Path(str(files("bloom41").joinpath(name)))


@dataclass(frozen=True)
class Actor:
    agent: str
    branch: str | None = None

    @property
    def scope(self):
        return self.branch or self.agent


class Agents:
    def __init__(self, store):
        self.store = store

    def bootstrap(self):
        self.create(
            "astra",
            "astra",
            "Maintain the owner's continuous relationship, direct work and personally review final answers.",
        )
        secret = self.store.control / "master.key"
        if not secret.exists():
            atomic(secret, secrets.token_bytes(32))
        from .memory import Memory, configure

        if configure(self.store) == "semantic":
            Memory(self.store).initialize("shared")
        else:
            shared = self.store.root / "workspace/shared/memory"
            (shared / "L2").mkdir(parents=True, exist_ok=True)
            for name in ("L0.md", "L1.md"):
                if not (shared / name).exists():
                    atomic(shared / name, b"")

    def path(self, actor):
        actor = Actor(actor) if isinstance(actor, str) else actor
        identifier(actor.agent)
        if actor.branch:
            identifier(actor.branch)
            return self.store.root / "workspace/branches" / actor.branch
        return self.store.root / "workspace/agents" / actor.agent

    def get(self, actor):
        actor = Actor(actor) if isinstance(actor, str) else actor
        row = self.store.latest("agent.created", actor.agent)
        if not row:
            raise ValueError("Unknown agent: " + actor.agent)
        if actor.branch:
            branch = self.store.latest("branch.created", actor.branch)
            if not branch or branch["data"]["owner"] != actor.agent:
                raise PermissionError("Branch does not belong to this identity")
        return row["data"]

    def all(self):
        return [row["data"] for row in self.store.events("agent.created")]

    def instruction_senders(self, actor):
        allowed = {"user"}
        if self.get(actor)["role"] == "sol":
            allowed.add("astra")
        if actor.branch:
            allowed.add(self.store.latest("branch.created", actor.branch)["data"]["parent_scope"])
        return allowed

    def task_origin(self, actor, packages):
        """Prefer the latest user direction, then an owner assignment with a known origin."""
        senders = self.instruction_senders(actor)
        user = assignment = inherited = None
        for packet in packages:
            origin = packet["metadata"].get("origin")
            inherited = inherited or origin
            if packet["kind"] != "message":
                continue
            # A late result can arrive on either side of a new instruction.
            if packet["sender"] == "user":
                user = origin or packet["id"]
            elif packet["sender"] in senders and origin:
                assignment = origin
        return user or assignment or inherited or packages[0]["id"]

    def can_fork(self, actor):
        return self.get(actor)["role"] in ("astra", "sol") and (
            not actor.branch or DELEGATION_POLICY == "recursive"
        )

    def delegation_guidance(self, actor):
        if self.get(actor)["role"] not in ("astra", "sol"):
            return ""
        if DELEGATION_POLICY == "flat":
            if actor.branch:
                return (
                    "Delegation policy: flat. You are a leaf investigation fork; fork_self is "
                    "unavailable. When a substantial independent question emerges, message "
                    + actor.agent
                    + " with the question, why it matters and relevant evidence, asking for "
                    "a new sibling investigation. Keep working on your original assignment; "
                    "do not absorb the separate investigation yourself. Follow-ups needed to "
                    "answer your existing question remain yours and need no permission. "
                    "Return your findings when that assignment is ready."
                )
            return (
                "Delegation policy: flat. Persistent Astra and Sol owners can each create "
                "and coordinate leaf investigations under their own identity. A Sol lead "
                "owns decomposition and forks for its research assignment; Astra may fork "
                "complementary work of its own. Flat does not prohibit a persistent Sol "
                "from forking. When new evidence or a leaf's request reveals a substantial "
                "independent question worth pursuing, create a new sibling with its own "
                "scope instead of adding that investigation to an existing leaf. Let the "
                "original leaf finish its assignment while you continue useful work and "
                "integrate the results. Routine follow-ups within an assignment remain "
                "with its investigator."
            )
        return (
            "Delegation policy: recursive. You and your investigation forks may create focused "
            "children within the assigned question. Reconsider the division of work as new "
            "evidence and ideas arrive, not just at the initial plan. When a substantial "
            "independent question merits attention, prefer a child or a well-placed existing "
            "worker while you continue distinct useful work. A fork needs no routine approval "
            "to split its assigned work; discuss material scope expansion with its lead. "
            "Integrate child findings and send useful updates to your own parent."
        )

    def terra(self, actor):
        return Actor("terra-" + actor.scope)

    def create_terra(self, actor):
        if self.get(actor)["role"] not in ("astra", "sol"):
            raise PermissionError("Only working owners have inbox controllers")
        return self.create(
            self.terra(actor).agent,
            "terra",
            "Gather context and monitor " + actor.scope + "; never perform its substantive work.",
        )

    def monitored(self, terra):
        if self.get(terra)["role"] != "terra" or not terra.agent.startswith("terra-"):
            raise PermissionError("Not an owner-scoped Terra")
        scope = terra.agent.removeprefix("terra-")
        branch = self.store.latest("branch.created", scope)
        actor = Actor(branch["data"]["owner"], scope) if branch else Actor(scope)
        self.get(actor)
        return actor

    def read_roots(self, actor):
        roots = [self.store.root / "workspace/shared"]
        if not actor.branch and self.get(actor)["role"] in ("astra", "sol"):
            roots.extend(
                self.path(Actor(actor.agent, row["subject"]))
                for row in self.store.events("branch.created")
                if row["data"]["owner"] == actor.agent
            )
        if self.get(actor)["role"] == "terra" and actor.agent.startswith("terra-"):
            owner = self.monitored(actor)
            roots.extend([self.path(owner), *self.read_roots(owner)])
        seen = set()
        while actor.branch and actor.branch not in seen:
            seen.add(actor.branch)
            row = self.store.latest("branch.created", actor.branch)
            if not row or row["data"]["owner"] != actor.agent:
                raise PermissionError("Invalid branch source grant")
            parent = row["data"]["parent_scope"]
            actor = Actor(actor.agent, parent if parent != actor.agent else None)
            roots.append(self.path(actor))
        return roots

    def create(self, name, role, responsibility, *, principal=None):
        identifier(name)
        if principal is not None and (principal != Actor("astra") or role != "sol"):
            raise PermissionError("Only continuous Astra creates persistent Sol identities")
        folded = name.casefold()
        if any(a["id"] != name and a["id"].casefold() == folded for a in self.all()):
            raise ValueError(
                "Identity differs from an existing name only by case; use the recorded identity"
            )
        if role == "sol" and (
            folded in ("astra", "user", "shared")
            or folded.startswith("terra-")
            or len(name) > 100
            or self.store.latest("branch.created", name)
        ):
            raise ValueError("Choose a non-reserved specialist name of at most 100 characters")
        old = self.store.latest("agent.created", name)
        if old:
            if (old["data"]["role"], old["data"]["responsibility"]) != (role, responsibility):
                raise ValueError("Existing identity has a different responsibility")
            self.materialize(Actor(name), old["data"])
            if role in ("astra", "sol"):
                self.create_terra(Actor(name))
            return old["data"]
        if role not in PROFILES or not responsibility.strip():
            raise ValueError("Give the agent a role and continuing responsibility")
        data = {
            "id": name,
            "role": role,
            "responsibility": responsibility,
            "profile": PROFILES[role],
            "turn_explanations": True,
        }
        self.store.event("agent.created", name, data, key="agent:" + name)
        self.materialize(Actor(name), data)
        if role in ("astra", "sol"):
            self.create_terra(Actor(name))
        return data

    def materialize(self, actor, data, *, source=None):
        from .memory import Memory, configure
        from .memory_guidance import role_text

        semantic = configure(self.store) == "semantic"
        root = self.path(actor)
        for folder in ("tools", "inbox", "outbound", "history", "work", "scratch", "sources"):
            (root / folder).mkdir(parents=True, exist_ok=True)
        memory = root / "memory"
        if actor.branch and not memory.exists() and not memory.is_symlink():
            memory.symlink_to(self.path(actor.agent) / "memory", target_is_directory=True)
        if not actor.branch and not semantic:
            (memory / "L2").mkdir(parents=True, exist_ok=True)
        atomic(
            root / "identity.toml",
            (
                f'id = "{actor.agent}"\nrole = "{data["role"]}"\n'
                + (f'branch = "{actor.branch}"\n' if actor.branch else "")
            ).encode(),
        )
        instructions = resource_directory("profiles") / (data["role"] + ".md")
        if not (root / "instructions.md").exists():
            atomic(
                root / "instructions.md",
                role_text(
                    instructions.read_text() if instructions.exists() else data["responsibility"],
                    data["role"],
                    semantic,
                ).encode(),
            )
        allowed = (
            CONTEXT_TOOLS
            if data["role"] in ("terra", "luna")
            else BASE_TOOLS + (["create_agent"] if actor == Actor("astra") else [])
        )
        if semantic and data["role"] in ("astra", "sol", "terra"):
            allowed = [*allowed, "memory"]
        if semantic and data["role"] in ("astra", "sol"):
            allowed = [*allowed, "memory_recall"]
        origin = source / "tools" if source else resource_directory("bundled")
        if not self.store.by_key("tools-seeded:" + actor.scope):
            for name in allowed:
                src = origin / (name + ".py")
                dest = root / "tools" / src.name
                if src.exists() and not dest.exists():
                    shutil.copyfile(src, dest)
            self.store.event(
                "tools.seeded",
                actor.scope,
                {"names": [p.stem for p in sorted((root / "tools").glob("*.py"))]},
                key="tools-seeded:" + actor.scope,
            )
        if not actor.branch and semantic and data["role"] in ("astra", "sol"):
            Memory(self.store).initialize(actor.agent)
        for name in () if actor.branch or semantic else ("L0.md", "L1.md"):
            path = root / "memory" / name
            if not path.exists():
                atomic(path, b"")

    def fork(self, principal, branch, seed, question):
        identifier(branch)
        data = self.get(principal)
        if not self.can_fork(principal):
            raise PermissionError("This identity cannot create forks under its delegation policy")
        actor = Actor(principal.agent, branch)
        record = {
            "owner": principal.agent,
            "parent_scope": principal.scope,
            "seed": seed,
            "question": question,
        }
        previous = self.store.latest("branch.created", branch)
        if not previous or "stable_prefix" in previous["data"]:
            record["stable_prefix"] = previous["data"]["stable_prefix"] if previous else True
        self.store.event("branch.created", branch, record, key="branch:" + branch)
        self.materialize(actor, data, source=self.path(principal))
        if seed.get("tools"):
            for spec in seed["tools"]:
                if spec["name"] != "create_agent":
                    atomic(
                        self.path(actor) / "tools" / (identifier(spec["name"]) + ".py"),
                        self.store.read(spec["source"]),
                    )
        self.create_terra(actor)
        return actor
