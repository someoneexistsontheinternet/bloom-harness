# Configurable role names

Names identify personas; roles, routing addresses and capabilities identify the
actual runtime objects. The defaults remain Astra, Sol, Terra and Luna. Renaming
a persona does not choose a different model, create an identity or transfer
authority.

Ordinary work and E2E evaluations use those familiar defaults. Alternative names
are available for later user-directed changes. The Iris/Rowan/Moss/Wren run below
is a completed substitution test, not a new default naming scheme.

The selected implementation is integrated into `cli-v4.2-experimental`, together
with the parallel inquiry/review workflow and profiler scrolling fix. Existing
workspaces retain their recorded contracts; adoption remains explicit through
the existing stopped-workspace tool/instruction synchronization commands.

## Setting names

For a new workspace, repeat `init --name ROLE=NAME`. For a stopped workspace,
`names --set ROLE=NAME` updates one or more labels together. `names` without a
setter displays the current mapping. The role keys are `astra`, `sol`, `terra`
and `luna`; labels may have spaces but must be distinct printable strings of
1–64 characters, without surrounding whitespace or braces.

The journal records complete `persona.names` revisions. There is no competing
editable configuration file and no per-turn configuration write. Repeating the
same setting is a no-op. Existing workspaces without a names record keep the
default labels until an explicit update.

The operator command uses the existing runtime lock so it cannot race a running
agent. It does not demand repair of old uncertain receipts or modify prepared
requests. Those remain governed by their original receipt/recovery rules.

## Instructions and relationships

Trusted role templates can use `{{names.astra}}`, `{{names.sol}}`,
`{{names.terra}}` and `{{names.luna}}`. Only this explicit namespace is expanded;
ordinary JSON, YAML and other braces are left alone. A misspelled role variable
fails before inference. Custom literal prose is not automatically searched and
rewritten.

The collaboration guidance mainly refers to the relevant collaborator, current
investigator, specialist lead, coordinator or parent. This keeps a fork's actual
lead distinct from the overall coordinator. A persistent specialist's lead address
is `astra`; a fork's parent address comes from its recorded assignment. Each gets
its own inbox-controller address. Tool descriptions and runtime notices describe
these relationships rather than assuming a particular persona name.

For example, with coordinator name Iris and specialist name Rowan, the continuous
coordinator still receives `target: astra`. Specialists and forks use their own
recorded routing addresses. Display names are not additional routing aliases.
Only the continuous coordinator can create persistent specialists, publish reviewed
user answers or approve shared memory; renaming leaves these checks unchanged.

## Cache and history

Initial snapshots render the template with the workspace's configured names. A
later name change supplies an explicit current-name notice in appended context.
The request-level instructions, tools and previous input remain frozen. Historical
names still refer to the same roles, and the current notice makes that relationship
explicit. Forks retain their parent's exact native prefix and receive current
naming information afterward when needed.

Name notices are deduplicated against the actual retained context, including after
restart, answer continuation and context replacement. A new user task cannot
silently restore an obsolete name. No authored message, source, memory file or
old request is rewritten. Explicit `tools sync --update-instructions` remains the
separate path for adopting new role/tool guidance, and renders accepted templates
using the current labels.

Stateless reading remains stateless. The configured reader label is available to
owners and the profiler; it does not turn a reader into an autonomous agent.

## Recorded views and validation

New profiler exports use configured labels for owner/controller/reader lanes and
the naming revision at a model request's start for that request's persona label.
Canonical IDs and profiles remain in the underlying receipts. Previously published
recordings are not rewritten just because a later workspace changes names.

Focused verification covers arbitrary names, explicit template substitution,
immutable native/fork prefixes, actual reviewed-answer delivery, unchanged role
permissions, continuation and restart, preserved legacy/prepared records, CLI
updates and profiler labels. The live plan is one fresh FRMI run with Iris, Rowan,
Moss and Wren, keeping the prior models, efforts, context limits and browser
concurrency. Inspect routing, substitution, cache and answer coverage independently;
no benchmark-specific facts or expected answer are supplied.

Offline verification: all 656 tests passed, including naming updates after accepted
role contracts, exact native/fork prefixes, controller continuation, compaction,
reviewed-message delivery and legacy workspaces. All 33 changed Python files
compiled and passed lint/format checks; the changed viewer module passed Node
syntax checking. Live results are recorded separately after the fresh FRMI run.


## Fresh FRMI verification

Frozen runtime `9d70a1f`, run `local-20261230_124535_985105`, used Iris / Rowan /
Moss / Wren with unchanged models, efforts, 1M contexts and six Safari slots.
The original question was unchanged and no prior answer or evidence was seeded.

| Check | Result |
|---|---|
| Actual agent requests with resolved naming map | 197/197 |
| Exact inherited fork prefixes | 10/10 |
| First fork calls with cache credit | 10/10 |
| Owner cache credit | 90.85% |
| Owner uncached input | 753,404 tokens; previous trial 893,025 |
| Reviewed answer delivered | 11m44s; previous trial 13m25s |
| Full runner lifetime | 14m26s; previous trial 18m48s |
| Model receipts | 284/284 completed; CLI exit 0 |
| Safari cleanup | Six owned windows closed; original three preserved |

The answer retained the shared November 11 rebound and the explicit
customer-built-facilities/lower-capital explanation. It did not develop the specific
CoreWeave earnings connection, despite a relevant reading reaching the final input.
That is a remaining coverage limitation, not evidence that every useful detail was
retained. One trial cannot attribute timing or quality differences to renaming.

Two tool jobs failed and were recovered through subsequent work. One coordinator
message was rejected for a missing public note and repaired. The audit found no
unresolved delivery, unused preparation or untracked authored turn. One candidate
received one explicit agreement and was published verbatim. Post-answer review and
task-definition review completed; one optional timing card remained unlaunched.

Display labels do not rewrite authored prose or IDs; model prose can still use a
canonical address as a name. No live compaction/shadow handover occurred in this run.
The offline tests separately cover name retention through context replacement.

Exact answer, graph and audits are in the integration checkout under
`artifacts/v42-role-names/local-20261230_124535_985105/`. The execution checkpoint is
`notes/v42-role-names/state.md`; the comparison records the unchanged settings and
keeps helper usage separate from owner cache statistics.
