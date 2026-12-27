"""Explicit task priorities; historical numeric scores keep their original meaning."""

SCALE = "named-v1"
LEGACY = "legacy-score-v1"
LEVELS = {
    "critical": "blocks an essential requirement or consequential decision",
    "high": "likely to materially change the answer or next decision",
    "normal": "useful supporting investigation",
    "low": "optional refinement",
}
GUIDE = (
    "Task priorities, highest first: "
    + "; ".join(f"{name} = {meaning}" for name, meaning in LEVELS.items())
    + ". Default: normal. Priority orders the board; it does not block execution or set message urgency."
)


def validate(value, *, named):
    if named:
        if not isinstance(value, str) or value not in LEVELS:
            raise ValueError("Use a named task priority: critical, high, normal or low")
    elif type(value) is not int:
        raise ValueError("This frozen legacy tool expects an integer priority score")
    return value


def fields(value, *, named):
    return {
        "priority": validate(value, named=named),
        "priority_scale": SCALE if named else LEGACY,
    }


def label(value, scale):
    if scale == SCALE:
        return f"{value} — {LEVELS[value]}"
    return f"legacy score {value} (larger numbers first; no named level assigned)"


def order(card):
    # There is no justified conversion between old unbounded scores and named
    # levels. Group the two scales rather than silently inventing equivalence.
    if card.get("priority_scale") == SCALE:
        return (0, list(LEVELS).index(card["priority"]), card["id"])
    return (1, -card["priority"], card["id"])


def proposals(values, *, named):
    result = []
    for value in values:
        value = dict(value)
        if named or "priority" in value:
            value["priority"] = validate(value.get("priority", "normal"), named=named)
        result.append(value)
    return result
