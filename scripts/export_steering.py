"""Export source-owned behavioral steering as readable text, without model calls."""

import argparse
import ast
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def variable(node):
    code = ast.unparse(node)
    names = {
        "actor.scope": "current recipient or actor ID",
        "actor.agent": "persistent owner ID",
        "self.agents.terra(actor).scope": "this actor's Terra ID",
        "branch['data']['question']": "fork assignment",
        "branch['data']['parent_scope']": "parent actor ID",
        "str(root)": "this branch's filesystem root",
        "self.agents.delegation_guidance(actor)": "delegation guidance printed above",
        "encoded(catalog).decode()": "ordinary action catalog omitted",
        "json.dumps(activity, ensure_ascii=False)": "recorded activity facts",
        "objective": "original task context",
        "SUMMARY_INSTRUCTION": "summary guidance printed above",
        "body.get('instructions', '')": "existing reader instructions",
        "exc.code": "previous failure code",
        "history['seq']": "answer history receipt number",
    }
    if code in names:
        return names[code]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "join":
            return "actual tool names" if "for c in calls" in code else "original incoming messages"
        if node.func.attr == "dumps":
            return "question, source reference and capture context"
    return code


def template(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return template(node.left) + template(node.right)
    if isinstance(node, ast.JoinedStr):
        return "".join(template(v) for v in node.values)
    if isinstance(node, ast.FormattedValue):
        return "<" + variable(node.value) + ">"
    return "<" + variable(node) + ">"


def expression(path, marker, *, function=None):
    tree = ast.parse((ROOT / path).read_text())
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    scope = (
        next(
            n
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function
        )
        if function
        else tree
    )
    matches = [
        n
        for n in ast.walk(scope)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and marker in n.value
    ]
    found = {}
    for node in matches:
        while isinstance(parents.get(node), (ast.BinOp, ast.JoinedStr)):
            node = parents[node]
        found.setdefault(template(node), node.lineno)
    if len(found) != 1:
        raise ValueError(
            f"Expected one distinct steering template {marker!r} in {path}: {len(found)}"
        )
    text, line = next(iter(found.items()))
    return line, text


def export():
    from bloom41.agents import PROFILES
    from bloom41.answer_reviews import FOLLOW_THROUGH
    from bloom41.evidence import READER_INSTRUCTION, SUMMARY_INSTRUCTION
    from bloom41.inbox import REVIEW_INSTRUCTIONS
    from bloom41.reader_watch import READER_REVIEW_INSTRUCTIONS, ReaderLimits
    from bloom41.recall import INSTRUCTIONS as RECALL_INSTRUCTIONS
    from bloom41.shadow import PROBE, ALIGN

    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    sections = [
        "BLOOM BEHAVIORAL STEERING\n"
        f"Source revision: {revision}\n"
        "These are Bloom's own role prompts and runtime reminders, not a transcript or a model response.\n"
        "Templates show dynamic values in <angle brackets>. Normal tool argument catalogs, task-specific\n"
        "assignments, retrieved evidence, accepted memory contents and native conversation history are\n"
        "not repeated here. Historical workspaces retain their frozen instructions.\n\n"
        "MODEL SETTINGS (configured reasoning effort; not a guarantee of time spent)\n"
        + "\n".join(
            f"{role.capitalize()}: {p['model']}; effort {p['effort']}; context {p['window']:,} tokens."
            for role, p in PROFILES.items()
        )
        + "\nFlat delegation: persistent Astra and Sol may create leaf forks. Leaves ask their owner for siblings.\n"
        "No shared model-concurrency slots or production request quota. Evaluation gates are operator-only.\n"
        f"Stateless reader safeguards: {ReaderLimits().output_tokens:,} output tokens, "
        f"{ReaderLimits().output_chars:,} text characters; one Terra review after 300 seconds; "
        "420-second per-attempt maximum, 840-second total ceiling. These are limits, not requests to use the time.\n"
        "No FRMI-, November-11-, CoreWeave- or finance-specific instruction is added by this export.\n"
        "\nWHAT THE CURRENT STEERING EMPHASIZES\n"
        "Depth: pursue further questions when they meaningfully improve the explanation; use judgment about details and implications.\n"
        "Collaboration: Sol shares preliminary interpretations and selected evidence; Astra gives feedback during the investigation.\n"
        "Delegation: the persistent lead launches useful independent leaves; drafting can proceed in a fork while research continues.\n"
        "Reuse: build on supported findings with their qualifications; reopen evidence for a concrete gap or a new inference.\n"
        "Completion: keep consequential unanswered parts owned; reconsider unsuccessful approaches and let evidence and user priorities determine readiness.\n"
        "Waiting: empty output parks; real input wakes the actor. No sleep/polling calls or acknowledgement loops.\n"
        "Finalization: delegated answers need an explicit assessment of the concrete draft; empty output is not agreement.\n"
        "The exact ownership, uncertainty, coordination and stopping guidance follows.\n"
    ]

    def add(title, source, text):
        sections.append(f"{'=' * 78}\n{title}\nSource: {source}\n{'=' * 78}\n\n{text.strip()}\n")

    for role in PROFILES:
        path = f"profiles/{role}.md"
        add(role.upper() + " — COMPLETE ROLE PROMPT", path, (ROOT / path).read_text())

    add(
        "ASTRA — POST-DELIVERY REVIEW",
        "src/bloom41/answer_reviews.py:FOLLOW_THROUGH",
        FOLLOW_THROUGH,
    )

    add(
        "TERRA — INBOX TIMING REVIEW (replaces the ordinary role prompt for this pass)",
        "src/bloom41/inbox.py:REVIEW_INSTRUCTIONS",
        REVIEW_INSTRUCTIONS,
    )
    add(
        "TERRA — SLOW READER REVIEW (one exceptional control pass)",
        "src/bloom41/reader_watch.py:READER_REVIEW_INSTRUCTIONS",
        READER_REVIEW_INSTRUCTIONS,
    )
    add(
        "LUNA — NUMBERED SOURCE READING",
        "src/bloom41/evidence.py:READER_INSTRUCTION",
        READER_INSTRUCTION,
    )
    add(
        "LUNA — SUMMARY GUIDANCE (also used for image-only reads)",
        "src/bloom41/evidence.py:SUMMARY_INSTRUCTION",
        SUMMARY_INSTRUCTION,
    )

    patterns = [
        (
            "CONCRETE ANSWER REVIEW REQUEST",
            "src/bloom41/answer_reviews.py",
            "the message body is the proposed user answer",
        ),
        (
            "UNREVIEWED FINAL ANSWER REPAIR",
            "src/bloom41/answer_reviews.py",
            "The final answer needs explicit review by your lead Sol",
        ),
        (
            "IDLE ANSWER REVIEW CHECK",
            "src/bloom41/loop.py",
            "Finalization of",
        ),
        ("IDLE CARD HANDOFF CHECK", "src/bloom41/board.py", "You delivered a report for"),
        (
            "UNSUBMITTED CARD — LEAD ESCALATION",
            "src/bloom41/board.py",
            "remains running after its idle worker consumed a completion check",
        ),
        (
            "REVIEWED SUBMISSION — LEAD DECISION CHECK",
            "src/bloom41/board.py",
            "You consumed the reviewed submission for",
        ),
        (
            "INVESTIGATION CARD ASSIGNMENT",
            "src/bloom41/board.py",
            "Investigate this card while the lead",
        ),
        (
            "WORKER HISTORICAL CONSULTATION",
            "src/bloom41/board.py",
            "Consult an earlier perspective on this investigation",
        ),
        (
            "PENDING REVIEWED SUBMISSION",
            "src/bloom41/board.py",
            "The reviewed evidence and original assessment are prepared.",
        ),
        (
            "MISSING REVIEW REPORT REPAIR",
            "src/bloom41/task_reviews.py",
            "Your retirement was requested, but no substantive assessment was delivered",
        ),
        (
            "HISTORICAL TASK REVIEW",
            "src/bloom41/task_reviews.py",
            "Review a proposed task-definition transition",
        ),
        (
            "PERSISTENT OWNER DELEGATION",
            "src/bloom41/agents.py",
            "Delegation policy: flat. Persistent",
        ),
        ("LEAF DELEGATION", "src/bloom41/agents.py", "Delegation policy: flat. You are a leaf"),
        (
            "FORK CONTEXT REMINDER",
            "src/bloom41/context.py",
            "Temporary self-fork. Investigate only:",
        ),
        (
            "AFTER A DELIVERED ANSWER",
            "src/bloom41/context.py",
            "You marked the following delivered message",
        ),
        (
            "ACTION BATCH REMINDER",
            "src/bloom41/context.py",
            "Action catalog for explain_self.tools_calling",
        ),
        (
            "QUIET BATCH CONTINUATION",
            "src/bloom41/loop.py",
            "Your tool batch has finished, but that response contained no final message",
        ),
        ("COMPACTION / HANDOFF MEMO", "src/bloom41/context.py", "Prepare a factual handoff memo"),
        ("SUPPLEMENTAL CONTEXT REQUEST", "src/bloom41/loop.py", "Gather only context useful to"),
        ("MONITORING REMINDER", "src/bloom41/loop.py", "Monitor the latest turn of"),
        (
            "LUNA — TASK CONTEXT REMINDER",
            "src/bloom41/loop.py",
            "Overall task context for this focused reading",
        ),
        (
            "LUNA — IMAGE-ONLY READING",
            "tools/bundled/extract.py",
            "Inspect this native image for the actual question",
        ),
        (
            "LUNA — DELIBERATE REPAIR ATTEMPT",
            "src/bloom41/models.py",
            "A previous reader attempt was stopped",
        ),
    ]
    for title, path, marker in patterns:
        line, text = expression(
            path, marker, function="interface" if title == "ACTION BATCH REMINDER" else None
        )
        add(title, f"{path}:{line}", text)

    add("MEMORY RECALL SELECTION", "src/bloom41/recall.py:INSTRUCTIONS", RECALL_INSTRUCTIONS)
    add("SHADOW CONTINUITY PROBE", "src/bloom41/shadow.py:PROBE", PROBE)
    add("SHADOW ALIGNMENT CHECK", "src/bloom41/shadow.py:ALIGN", ALIGN)

    path = "tools/bundled/explain_self.py"
    tree = ast.parse((ROOT / path).read_text())
    run = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "run")
    add(
        "EXPLAIN_SELF — OBSERVATIONS AND ACTION PURPOSE",
        f"{path}:{run.lineno}",
        ast.get_docstring(run),
    )
    add(
        "CONTEXT THAT ALSO SHAPES BEHAVIOR",
        "src/bloom41/context.py; src/bloom41/agents.py",
        "Each actor also receives its identity, responsibility, own Terra, accepted memory, task assignments, "
        "actual messages, evidence and native history. Forks inherit their parent's full selected context "
        "plus the fork assignment. These are variable inputs, not another fixed analytical checklist. "
        "Invalid tool envelopes and missing final message bodies receive factual repair errors. "
        "Those errors enforce executable arguments/delivery, not semantic acceptance of a research report.",
    )
    return "\n".join(sections)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    text = export()
    args.output.write_text(text)
    print(f"Wrote {len(text):,} characters to {args.output}; no model calls.")


if __name__ == "__main__":
    main()
