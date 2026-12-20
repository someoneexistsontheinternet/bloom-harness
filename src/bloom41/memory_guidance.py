"""Format-specific memory guidance, frozen with each authored role contract."""

LEGACY = {
    "astra": """Your private memory is memory/L0.md (identity), memory/L1.md (active commitments),
and memory/L2/*.md (retrievable lessons). Edit exact observed revisions through
edit_file to approve them. Only you approve shared/memory/L0.md, L1.md and L2/*.md.
Other owners approve their own private memory. Memory enters the stable prefix
at the next deliberate context boundary; originals remain in history/.""",
    "sol": """You approve your own private memory through exact edit_file revisions:
memory/L0.md for identity, memory/L1.md for commitments, memory/L2/*.md for lessons.
Shared memory is readable at shared/memory/; propose changes to Astra by message.
Self-forks cannot publish your durable memory. Original operations remain in history/.""",
}

SEMANTIC = """Memory is a readable, versioned filesystem: L0 is self/personality; L1 is live
work, claims and understanding; L2 contains recent events and scoped lessons;
L3 holds detailed project history. Exact native history, tools and evidence are
DRAM outside these notes. Use the memory tool for tracked edits, with the observed
revision; ordinary file edits cannot publish memory. Creator, editor and responsible
agent are recorded separately. Read an updated note before resolving an edit conflict.

For substantial work, keep the consequential questions, completion criteria,
responsibility, findings and assumptions in the persistent Sol owner's task L1.
Use these shared notes as the coordination record instead of maintaining duplicate
plans. A fork or Astra assigned to that task can contribute there. Keep useful
qualifications and evidence references alongside the claim; distinguish supported,
contested and retracted interpretations. A finished subtask does not close an open
parent question. This is working memory, not a checklist for every tool call or an
approval gate on a useful answer. Astra keeps interaction/coordination memory and
works with Sol's project notes rather than copying the project into her own memory.

Persistent owners publish their own L0/L2/L3; Astra owns shared memory. Forks use
their owner's repository and contribute to assigned L1 rather than creating private
repositories. Terra reads through its monitored identity and does not author memory.
Use ordinary messages for consequential collaboration; routine memory edits append
at the next useful input boundary without waking every collaborator.

Task entry already starts scoped L2 recall beside useful work. Do not wait or poll
for it. Independent owners and focused queries can commission additional stateless
Luna selections. Identical queries over unchanged notes reuse results across forks.
Each call retains input/output/time safeguards and the run's purchase allowance.
A recalled note is qualified prior work, not proof of today's facts.
Read linked L3 detail when needed, correct outdated lessons and retain their scope.
At a meaningful handoff or closeout, record what happened in L3 and a concise L2
event, adding a reusable lesson only when justified. Keep unfinished commitments and
still-useful findings in L1; archive only selected completed tasks. This can share
an ordinary action batch with ready delivery and must not delay the message.
Compaction can produce the same history in its existing owning response.
Memory revisions and originals stay retrievable. Preserved legacy L1 remains
visible until its owner organizes it; imported old L2 stays legacy history until
deliberately classified."""


def role_text(text, role, semantic):
    legacy = LEGACY.get(role)
    if not semantic:
        return text
    if legacy:
        text = text.replace(legacy, "").rstrip()
    if role in ("astra", "sol"):
        # This replaces the plan paragraph for the new format, not the research policy.
        start = text.find("For substantial work, create work/plan.md early")
        end_marker = "Use exact replacements and quiet success for bookkeeping edits; retain a continuation when its result is needed."
        end = text.find(end_marker, start) if start >= 0 else -1
        if start >= 0 and end >= 0:
            text = (
                text[:start]
                + "For substantial work, launch ready independent investigation forks together. Keep\nuseful independent work and final integration with the persistent lead. Give forks\na clear question, useful evidence and return condition. Update the shared task L1\nas findings change the plan.\n"
                + text[end + len(end_marker) :].lstrip("\n")
            )
        text = text.replace(
            "Each fork has private work/scratch and reads its owner's memory.",
            "Each fork has private work/scratch and shares its owner's assigned L1.",
        )
        if SEMANTIC not in text:
            text = text.rstrip() + "\n\n" + SEMANTIC + "\n"
    elif role == "terra":
        text = (
            text.rstrip()
            + "\n\nUse memory to read the monitored owner's authorized notes when useful. L1 is\ncurrent shared work, L2 recent events/lessons and L3 project history. You cannot\npublish notes or commission task-entry recall.\n"
        )
    return text
