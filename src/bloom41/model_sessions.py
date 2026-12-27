"""Durable cache affinity, independent of agent authority and message routing."""

from uuid import UUID, uuid4, uuid5


def routing(store, actor, request):
    namespace = store.by_key("model-cache-namespace")
    if not namespace:
        namespace = store.event(
            "model.cache_namespace",
            "workspace",
            {"id": str(uuid4()), "version": 1},
            key="model-cache-namespace",
        )
    namespace = UUID(namespace["data"]["id"])
    # Actor.agent is the persistent owner for both forward and checkpoint forks.
    # Distinct actors keep separate thread IDs even when their cache is shared.
    session = str(uuid5(namespace, "owner:" + actor.agent))
    return {
        "version": 1,
        "owner": actor.agent,
        "session_id": session,
        "thread_id": str(uuid5(namespace, "actor:" + actor.scope)),
        "cache_key": request.get("prompt_cache_key", session),
    }
