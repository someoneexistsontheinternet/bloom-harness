import sys

import pytest

from bloom41.agents import Actor
from bloom41.loop import Loop
from bloom41.memory import Memory, Records, Repository
from bloom41.tool import resolve_path
from test_delivery import done
from test_executable_explain import batch, entry
from test_models_context import Scripted
from test_task_memory_scopes import team


def workspace(path):
    loop = Loop(path, Scripted(), memory_format="semantic", trusted_tools=sys.platform != "darwin")
    return loop, team(loop)


def revision(loop, owner="lead"):
    return Repository(loop.store, owner).version()["revision"]


def test_git_batch_merges_untouched_notes_and_rejects_same_note_conflicts(tmp_path):
    loop, (_, lead, _, _) = workspace(tmp_path)
    try:
        memory, initial = Memory(loop.store), revision(loop)
        first = memory.publish(
            lead,
            "lead",
            initial,
            [{"path": "L2/first.md", "text": "First lesson"}],
            operation="first",
        )
        second = memory.publish(
            lead,
            "lead",
            initial,
            [{"path": "L2/second.md", "text": "Second lesson"}],
            operation="second",
        )
        assert first["revision"] != second["revision"]
        assert memory.read(lead, "lead", "L2/first.md")["text"] == "First lesson"
        assert memory.read(lead, "lead", "L2/second.md")["text"] == "Second lesson"
        with pytest.raises(ValueError, match="revision changed"):
            memory.publish(
                lead,
                "lead",
                initial,
                [{"path": "L2/first.md", "text": "Stale rewrite"}],
                operation="stale",
            )
        assert revision(loop) == second["revision"]
        assert (
            memory.publish(
                lead,
                "lead",
                initial,
                [{"path": "L2/second.md", "text": "Second lesson"}],
                operation="second",
            )
            == second
        )
        with pytest.raises(ValueError, match="reused"):
            memory.publish(
                lead,
                "lead",
                initial,
                [{"path": "L2/second.md", "text": "Changed replay"}],
                operation="second",
            )
        assert (
            Repository(loop.store, "lead").git("rev-list", "--count", Repository.ref).strip()
            == b"3"
        )
    finally:
        loop.store.close()


@pytest.mark.parametrize(
    "interruption", ["memory.git_prepared", "memory.published", "memory.projected"]
)
def test_batch_recovers_across_git_receipt_and_projection_boundaries(
    tmp_path, monkeypatch, interruption
):
    loop, (_, lead, _, _) = workspace(tmp_path)
    memory, initial = Memory(loop.store), revision(loop)
    repo = Repository(loop.store, "lead")
    edits = [
        {"path": "L2/lesson.md", "text": "Qualified lesson"},
        {"path": "L3/project/episode.md", "text": "Exact outcome and remaining work"},
    ]
    original_event = loop.store.event

    def interrupt(kind, *args, **kwargs):
        if kind == interruption:
            raise RuntimeError("Controlled interruption")
        return original_event(kind, *args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(loop.store, "event", interrupt)
            with pytest.raises(RuntimeError, match="Controlled interruption"):
                memory.publish(lead, "lead", initial, edits, operation="coherent")
        memory.recover("lead")
        result = memory.publish(lead, "lead", initial, edits, operation="coherent")
        assert result["status"] == "published"
        assert repo.git("rev-list", "--count", repo.ref).strip() == b"2"
        assert len(loop.store.events("memory.published", "lead")) == 1
        for edit in edits:
            assert memory.read(lead, "lead", edit["path"])["text"] == edit["text"]
            assert (loop.agents.path(lead) / "memory" / edit["path"]).read_text() == edit["text"]
    finally:
        loop.store.close()


def test_record_rollback_is_a_new_attributed_revision_and_retains_old_versions(tmp_path):
    loop, (astra, lead, peer, task) = workspace(tmp_path)
    try:
        memory = Memory(loop.store)
        first = memory.publish(
            lead,
            "lead",
            revision(loop),
            [
                {
                    "record": {
                        "kind": "claim",
                        "title": "A scoped inference",
                        "details": "Only in setting A.",
                        "justification": "Source r123 lines 4–8",
                        "status": "hypothesis",
                    }
                }
            ],
            operation="create-claim",
            task=task,
        )
        path = first["files"][0]
        old = memory.read(peer, "lead", path)
        second = memory.publish(
            peer,
            "lead",
            first["revision"],
            [
                {
                    "path": path,
                    "record": {
                        "status": "contested",
                        "justification": "The condition needs another check.",
                    },
                }
            ],
            operation="contested",
            task=task,
        )
        restored = memory.publish(
            astra,
            "lead",
            second["revision"],
            [{"path": path, "restore": first["revision"]}],
            operation="restore",
            task=task,
        )
        assert restored["revision"] not in (first["revision"], second["revision"])
        meta, body = Records.parse(memory.read(astra, "lead", path)["text"])
        assert meta["edited_by"] == "astra" and meta["created_by"] == "lead"
        assert meta["status"] == "hypothesis" and "Source r123" in body
        assert memory.read(astra, "lead", path, first["revision"])["text"] == old["text"]
        with pytest.raises(ValueError, match="record fields"):
            memory.publish(
                lead,
                "lead",
                restored["revision"],
                [{"path": path, "text": "Unattributed rewrite"}],
                operation="raw",
            )
    finally:
        loop.store.close()


def test_invalid_later_edit_never_partially_publishes_the_batch(tmp_path):
    loop, (_, lead, _, task) = workspace(tmp_path)
    try:
        initial = revision(loop)
        with pytest.raises(ValueError):
            Memory(loop.store).publish(
                lead,
                "lead",
                initial,
                [
                    {
                        "record": {
                            "title": "Task",
                            "details": "Keep the finding",
                            "criteria": "Check source",
                        }
                    },
                    {"path": "DRAM/raw.json", "text": "Not semantic memory"},
                ],
                operation="invalid",
                task=task,
            )
        assert revision(loop) == initial
        assert not loop.store.events("memory.publish_intent")
        assert len(loop.store.events("memory.record_prepared")) == 1  # A draft, not adoption.
        assert not list((loop.agents.path(lead) / "memory/L1").rglob("w*.md"))
    finally:
        loop.store.close()


async def test_real_worker_publishes_exact_declared_batch_without_an_approval_turn(tmp_path):
    loop, (_, lead, _, task) = workspace(tmp_path)
    args = {
        "operation": "publish",
        "revision": revision(loop),
        "notify": False,
        "changes": [
            {
                "record": {
                    "title": "Verify a condition",
                    "details": "Inspect the original.",
                    "criteria": "Preserve the qualification",
                    "responsible": "peer",
                }
            }
        ],
    }
    loop.models.provider.result = {
        "status": "completed",
        "output": [batch(entry("memory", **args))],
    }
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        await loop.advance(lead, [loop.package("lead-assignment")])
        job = next(j for j in loop.jobs.states() if j["name"] == "memory")
        state = await done(loop.jobs, job["id"])
        assert state["status"] == "completed", state
        result = loop.store.json(state["result"])
        assert result["status"] == "published" and result["attention"] is False
        assert len(loop.models.provider.requests) == 1
        assert "files" not in result
        text = Memory(loop.store).read(lead, "lead", result["changed_paths"][0])["text"]
        meta, _ = Records.parse(text)
        assert meta["created_by"] == "lead" and meta["responsible"] == "peer"
        assert meta["task"] == task
        await loop.notify_jobs()
        packet = next(p for p in loop.messages.pending(lead) if p["sender"] == "tool:memory")
        assert len(packet["attachments"]) == 1
        assert not loop.store.events("model.failed")
        assert not list(loop.agents.path(lead).rglob(".git"))
        with pytest.raises(PermissionError):
            resolve_path(loop.agents.path(lead), "memory/L0.md", write=True)
        defaults = {
            k: v["default"]
            for k, v in job["schema"]["parameters"]["properties"].items()
            if "default" in v
        }
        changed = {**defaults, **args, "changes": [{"path": "L0.md", "text": "Different effect"}]}
        with pytest.raises(PermissionError, match="payload differs"):
            await loop.semantic_memory_api(lead, job, changed)
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_legacy_workspace_is_not_silently_migrated(tmp_path):
    loop = Loop(tmp_path, Scripted())
    files = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.md"))
    loop.store.close()
    with pytest.raises(ValueError, match="explicit migration"):
        Loop(tmp_path, Scripted(), memory_format="semantic")
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.md")) == files


async def test_recorded_publication_metadata_can_be_notified_without_replaying_the_write(tmp_path):
    loop, (_, lead, _, task) = workspace(tmp_path)
    try:
        job = loop.jobs.submit(
            lead,
            "memory",
            {
                "operation": "publish",
                "revision": revision(loop),
                "changes": [{"path": "L2/lesson.md", "text": "Keep this qualification."}],
            },
            job_id="recorded-memory-job",
        )
        result = Memory(loop.store).publish(
            lead,
            "lead",
            revision(loop),
            job["arguments"]["changes"],
            operation=job["id"],
            task=task,
        )
        loop.jobs.state(job["id"], "completed", result=loop.store.put(result))
        publications = len(loop.store.events("memory.published"))
        await loop.notify_jobs()
        await loop.notify_jobs()
        packets = [p for p in loop.messages.pending(lead) if p["sender"] == "tool:memory"]
        assert len(packets) == 1 and len(packets[0]["attachments"]) == 1
        assert len(loop.store.events("memory.published")) == publications
        assert not loop.store.events("model.started")
    finally:
        loop.store.close()


async def test_leaf_worker_can_contribute_l1_but_cannot_publish_private_lessons(tmp_path):
    loop, (_, lead, _, task) = workspace(tmp_path)
    memory = Memory(loop.store)
    published = memory.publish(
        lead,
        "lead",
        revision(loop),
        [
            {
                "record": {
                    "title": "Check",
                    "details": "Keep the conditional finding",
                    "criteria": "Read original",
                }
            }
        ],
        operation="initial-task",
        task=task,
    )
    request, definitions = loop.context.request(lead, [])
    loop.save_turn({"id": "seed", "scope": lead.scope, "origin": "question", "status": "completed"})
    branch = loop.agents.fork(
        lead,
        "branch-contribution",
        {"request": loop.store.put(request), "tools": definitions, "turn": "seed"},
        "Verify the finding",
    )
    loop.messages.deliver(
        lead.scope,
        branch.scope,
        "Check this condition",
        message_id="branch-assignment",
        metadata={"origin": "question"},
    )
    loop.models.provider.result = {
        "status": "completed",
        "output": [
            batch(
                entry(
                    "memory",
                    operation="publish",
                    owner="lead",
                    revision=published["revision"],
                    changes=[
                        {
                            "path": published["files"][0],
                            "record": {"status": "done", "responsible": branch.scope},
                        }
                    ],
                ),
                entry(
                    "memory",
                    operation="publish",
                    owner="lead",
                    revision=published["revision"],
                    changes=[
                        {"path": "L2/lesson.md", "text": "Requires persistent owner approval"}
                    ],
                ),
            )
        ],
    }
    loop.models.grant(1)
    await loop.jobs.start()
    try:
        await loop.advance(branch, [loop.package("branch-assignment")])
        jobs = [j for j in loop.jobs.states() if j["name"] == "memory"]
        states = [await done(loop.jobs, job["id"]) for job in jobs]
        assert [state["status"] for state in states] == ["completed", "failed"], states
        meta, _ = Records.parse(memory.read(lead, "lead", published["files"][0])["text"])
        assert meta["created_by"] == "lead" and meta["edited_by"] == branch.scope
        assert meta["responsible"] == branch.scope and meta["status"] == "done"
        assert "L2/lesson.md" not in Repository(loop.store, "lead").paths()
        assert len(loop.models.provider.requests) == 1
    finally:
        await loop.jobs.close()
        loop.store.close()


def test_current_revision_and_projected_files_do_not_replay_all_history(tmp_path, monkeypatch):
    loop, (_, lead, _, _) = workspace(tmp_path)
    try:
        memory, repo = Memory(loop.store), Repository(loop.store, "lead")
        latest = memory.publish(
            lead,
            "lead",
            revision(loop),
            [{"path": "L2/lesson.md", "text": "Current"}],
            operation="publish",
        )
        events = loop.store.events
        reads = []

        def measured(kind=None, subject=None, **kwargs):
            if kind == "memory.published" and subject == "lead":
                reads.append(kwargs.get("after", 0))
            return events(kind, subject, **kwargs)

        monkeypatch.setattr(loop.store, "events", measured)
        assert repo.version()["revision"] == latest["revision"]
        assert repo.read("L2/lesson.md", latest["revision"])["text"] == "Current"
        memory.materialize("lead")
        assert reads and all(number > 0 for number in reads)
    finally:
        loop.store.close()


def test_bare_repository_deletion_preserves_history_and_stays_deleted_after_restart(tmp_path):
    loop, (_, lead, _, _) = workspace(tmp_path)
    memory = Memory(loop.store)
    first = memory.publish(
        lead,
        "lead",
        revision(loop),
        [{"path": "L2/retired.md", "text": "Previous lesson"}],
        operation="create",
    )
    deleted = memory.publish(
        lead,
        "lead",
        first["revision"],
        [{"path": "L2/retired.md", "text": None}],
        operation="delete",
    )
    assert deleted["status"] == "published"
    assert (
        memory.read(lead, "lead", "L2/retired.md", first["revision"])["text"] == "Previous lesson"
    )
    with pytest.raises(FileNotFoundError):
        memory.read(lead, "lead", "L2/retired.md")
    loop.store.close()
    reopened = Loop(tmp_path, Scripted())
    try:
        assert "L2/retired.md" not in Repository(reopened.store, "lead").paths()
        assert not (reopened.agents.path(lead) / "memory/L2/retired.md").exists()
        assert (
            Repository(reopened.store, "lead").git("rev-list", "--count", Repository.ref).strip()
            == b"3"
        )
    finally:
        reopened.store.close()
