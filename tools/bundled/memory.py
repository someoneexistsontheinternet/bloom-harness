INTERACTIVE = True


async def run(
    tool,
    operation: str,
    owner: str | None = None,
    path: str | None = None,
    revision: str | None = None,
    query: str | None = None,
    changes: list[dict] | None = None,
    task: str | None = None,
    recipient: str | None = None,
    enabled: bool = True,
    notify: bool = True,
):
    """Read/list/search/history or publish a coherent Git memory batch. Owner defaults to your persistent identity. Read/history need a path; search needs query. Publish needs the observed revision and changes: [{path,text}] for notes, [{record:{kind:'task',title,details,criteria,responsible,status}}] for new L1 tasks, or kind:'claim' with justification. New records use the current task unless task is supplied. Update a record with {path,record:{status,...}}; restore an older version with {path,restore:'m123'}. Task status is open, working, blocked, done or retired; claim status is hypothesis, supported, contested or retracted. Authorship is stamped by the harness. Concurrent unrelated notes can merge; conflicting note edits require a fresh read. L1 is collaborative within an assigned task; private L0/L2/L3 writes belong to their owner. Share grants/revokes one non-L0 note's read access using path, recipient and enabled. Closeout uses changes:[{episode,event,lessons:[{title,scope,text}],completed:[task_path],references:[location]}] to publish L3 detail and L2 events/lessons together. Only selected task records retire; their criteria, other open tasks and useful claims remain. Set notify=false for bookkeeping whose result need not wake you."""
    result = await tool.request(
        "memory",
        operation=operation,
        owner=owner,
        path=path,
        revision=revision,
        query=query,
        changes=changes,
        task=task,
        recipient=recipient,
        enabled=enabled,
        notify=notify,
    )
    # These are repository-relative change names, not transferable work files.
    if operation in ("publish", "closeout") and "files" in result:
        result = {**result, "changed_paths": result["files"]}
        del result["files"]
    return {**result, **({"attention": False} if not notify else {})}
