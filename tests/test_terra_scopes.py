import pytest

from bloom41.agents import Actor, Agents
from bloom41.store import Store
from bloom41.tool import resolve_path


def test_forks_have_distinct_terra_identities_and_read_grants(tmp_path, monkeypatch):
    monkeypatch.setattr("bloom41.agents.DELEGATION_POLICY", "recursive")
    store = Store(tmp_path)
    try:
        agents = Agents(store)
        agents.bootstrap()
        agents.create("lead", "sol", "Research", principal=Actor("astra"))
        owner = Actor("lead")
        first = agents.fork(owner, "branch-one", {}, "Check A")
        second = agents.fork(owner, "branch-two", {}, "Check B")
        child = agents.fork(first, "branch-child", {}, "Check A1")
        assert len({agents.terra(a) for a in (owner, first, second, child)}) == 4
        for actor in (owner, first, second, child):
            terra = agents.terra(actor)
            assert agents.get(terra)["role"] == "terra"
            assert agents.monitored(terra) == actor
            assert agents.path(terra).is_dir()
            assert agents.path(actor) in agents.read_roots(terra)
        own = agents.path(first) / "work/evidence.txt"
        sibling = agents.path(second) / "work/evidence.txt"
        own.write_text("A")
        sibling.write_text("B")
        terra = agents.terra(first)
        assert resolve_path(agents.path(terra), own, read_roots=agents.read_roots(terra)) == own
        with pytest.raises(PermissionError):
            resolve_path(agents.path(terra), sibling, read_roots=agents.read_roots(terra))
        with pytest.raises(PermissionError):
            resolve_path(agents.path(terra), own, read_roots=agents.read_roots(terra), write=True)
        assert agents.path(first) in agents.read_roots(agents.terra(child))
        assert agents.path(second) not in agents.read_roots(agents.terra(child))
        assert len([a for a in agents.all() if a["role"] == "sol"]) == 1
        before = len(store.events("agent.created"))
        agents.create_terra(first)
        assert len(store.events("agent.created")) == before
    finally:
        store.close()
