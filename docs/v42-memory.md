# v4.2 memory and historical review

The working branch is `cli-v4.2-experimental`. The continuous identity, asynchronous
message loop and native histories are retained. No v4.1/main migration is implied.

## Objects and flow

`TaskBoard` adds an operational investigation layer to these memory primitives.
Each owner card records its original question, current expectations, definition
revision, task-author checkpoint, assigned worker, priority, root request and
parent-card lineage. Card creation and normal fork launch are one declared action.
The first worker request supplies a second selectable historical checkpoint.
Historical consultations are requested by the investigator, report back to it,
and accompany its final submission verbatim. Only the current persistent owner
can accept or revise the card. New findings may propose linked cards while earlier
work is still running; parent links alone do not delay launch.

Updated tools declare the `named-v1` priority contract: critical, high, normal,
low, in descending importance, with normal as the default. Critical blocks an
essential requirement or consequential decision; high is likely to materially
change the answer or next decision; normal is supporting investigation; low is
optional refinement. Follow-up proposals use the same meanings and validation.
Old integer tools/cards remain `legacy-score-v1`, ordered larger-first in a
separate display group. Only an explicit owner priority update assigns a named
meaning to an old card. Recorded native requests and old scores remain unchanged.
Broker argument checks use defaults from the job's frozen schema, so upgrading
the runtime does not reinterpret defaults in older tool files.

The board publishes owner-approved Markdown under `memory/L1/board/` through the
same accepted-memory/Git mechanism. Live worker/submission state is a disposable
projection of `board.*` events, separate from a lead's accepted definition. Card
files are managed by board tools; ordinary memory notes remain editable normally.
The root instruction origin is preserved across cards, workers and consultants.
Consultation/submission messages request attention because the recipient has a
concrete decision to make, even if some evidence repeats. They do not interrupt a
running stream or implicitly cancel work. Every historical report stays separately
attributed; current workers cannot replace it with their own summary.

The older `review_task` file-transition interface remains available for whole-task
memory reviews. Board consultations are a distinct worker-initiated workflow,
with the same native-prefix and read-only historical-fork boundaries.

| Object | Responsibility |
|---|---|
| `MemoryFiles` | Plain Markdown revisions; actual caller, prior source and authoring checkpoint; recoverable private Git mirror |
| `TraceIndex` | Rebuildable SQLite branch/turn/task/entity indexes and full-text search over unique original contributions |
| `Checkpoints` | Authorized historical input plus exact native response/acknowledgment tail; no execution replay |
| `TaskReviews` | Frozen revision proposal, historical reviewer, ordinary report, exact owner-applied change |
| `MemoryViews` | Readable catalogs, recent exchanges, active definitions and deterministic reboot view |
| `MemoryRecall` | Explicit stateless Luna selection plus local FTS; durable content-based reuse and partial timeout results |
| `Cutovers` | Read-only continuity checks, ongoing normal work, idle-boundary catch-up and atomic snapshot publication |
| `tool_sync` | Idle-only bundled-tool upgrades and explicit contract adoption without overwriting custom files |

An L1 file holds the task's purpose, expectations and current work. It can contain
several subtasks as ordinary Markdown. Its root assignment has one identity and an
immutable original prompt. Editing it records a new revision and checkpoint; it
does not silently edit the original user request.

For completion or a material change, the owner proposes exact new text with
`review_task`. A Terra-free fork receives the context that defined that revision,
the proposal, new evidence and later relevant instructions. It reports what the
evidence supports and what remains unresolved. The owner continues useful work,
consumes the report, then decides whether to apply that exact proposal. A changed
base revision or later instruction makes the application stale. Completion,
cancellation and supersession require a review reference; ordinary notes do not.
This is version/authority enforcement, not a runtime claim that the reviewer is
correct. The owner must interpret disagreement. A rejected proposal can be revised
and reviewed again. Report delivery never waits for a board approval.
If a reviewer requests retirement with only tool calls, the runtime retains the
pending retirement and requests its missing final-field assessment. An explanation
note is not treated as a delivered report. An earlier incomplete review retirement
can be reactivated for this repair without replaying its completed operations.

## Memory layout and authority

```text
memory/
  L0.md                  identity
  entities/*.md          private working models of continuing collaborators
  L1/<task>.md           current definitions, commitments, findings and open work
  L2/**/*.md             recent events and reusable learning
  L3/**/*.md             older project accounts
  .git/                  private revision mirror, written only on edits
```

Legacy `L1.md` and `L2/*.md` remain readable. DRAM is the retained immutable native
history, sources, outputs and journal, not another Markdown tier. Existing payload
packing remains lossless and reversible. The accepted journal/object pair is the
recovery authority; Git provides readable history without per-read subprocesses.

The persistent owner publishes its own private memory. Forks propose changes by
message; Astra owns shared memory. Astra can retrieve Sol operational task history,
but not private entity profiles or raw native prompts. Other Sols remain isolated.
This implementation does not introduce unrestricted cross-owner board edits or a
second structured schema hidden inside Markdown.

## Context and cache behavior

Historical forks preserve the request's native instructions, tools and input
prefix byte-for-byte, optionally followed by the exact completed response and
immediate tool acknowledgments. Later asynchronous results must arrive as explicit
evidence. A leaf may make one ancestral audit; ordinary investigation remains flat.
Explicit `finish_branch` retires a branch only after deliveries/jobs settle. New
genuine messages can reactivate it; replaying an old receipt cannot.

Recent views are frozen at initialization/rebuild, not regenerated into the prefix
on every turn. Active tasks survive the recent-task limit. Changed memory appends
against what is actually retained. Retrieval indexes source contributions once,
not every inherited request or derived recall result. Recall caches completed Luna
selections by scoped catalog content, query and selector configuration. A changed
journal counter alone does not cause another purchase. Missing archives and partial
selector failures remain explicit. Recall uses a wall deadline, not an output cap.

Optional shadow handover uses two owner-profile control calls, not two live
effectful identities. A candidate probe describes continuity; the old view judges
it. Control outputs never execute tools. At promotion the runtime retains exact
later history, current memory updates and delivery outcomes, and compares the
generation/cursors atomically. The new `through` cursor covers only included
history. Interrupted publication resumes without buying the check again. A failed
check keeps the original working view; no automatic retry loop is introduced.
The model check is useful evidence, not proof of all semantic continuity. Stable
prefixes allow provider caching; cache availability/retention are provider facts.

## Verification

1. Offline task-review cases: omitted original requirement, justified changed
   requirement, consumed report before application, substituted proposal, stale
   revision/instruction, read-only reviewer, exact history pairs and retirement.
2. Offline memory/retrieval cases: owner privacy, Markdown revision recovery,
   deterministic reindex, no duplicated recent/native histories, parallel selectors,
   exact reuse, timeout partials and explicit near-window omissions.
3. Offline handover cases: normal delivery during checking, late evidence and
   delivery receipts, atomic-race catch-up, refusal/tool-call rejection, interrupted
   publication, shutdown and restart without replay.
4. Upgrade checks: legacy additions, known old tools, custom file preservation,
   idle lock, interrupted sync, frozen history and explicit contract adoption.
5. Full offline suite, formatting/compilation and a short browser-free live
   continuity/revision exercise using the configured Astra/Sol/Luna profiles.
   Record actual cache usage, physical purchases, latency and receipt completeness.

A short live test answers whether these mechanisms work together under real model
behavior. It does not establish months-long continuity, semantic recall quality
over a year of work, or improved FRMI answer quality. Those remain separate trials.

### Active-board live validation (2026-12-28)

The fresh FRMI trial on `6e5ff86` completed three investigation cards, three
worker-initiated historical consultations, three reviewed submissions and three
lead accept decisions. Each submission first prepared attachments without prose,
then delivered the next final response through the existing draft path. All three
original assessments were attached unchanged and present in the deciding lead's
actual input. Eight forks retained exact native instruction/tool/history prefixes;
Astra/Sol input received 91.4% cache credit. A separate historical review of Sol's
overall L1 task was consumed before its completion revision was applied.

The first answer arrived after 12m32s; background work ended after 14m49s. All
290 physical purchases have terminal receipts: 288 completed and two cancelled
readers retain remote uncertainty. The CLI exited 2 because four Safari windows
were quarantined after navigation failures. Separate verified operator cleanup
restored the original three windows; the original failure receipts were preserved.
All authored delivery intents settled. This is validation of the board handoff
mechanism, not a clean browser result.

Two follow-up proposals were retained, but no parent-linked follow-up card was
launched. The answer retained the lower-capital explanation while leaving the
November 11 move unresolved. This trial therefore does not demonstrate sustained
multi-wave hypothesis exploration or improved coverage. Card revisions, the
worker-start anchor and stale-draft rejection have offline coverage, not live
coverage from this trial. The full offline suite passed 575 tests.

The earlier `e7497f1` trial remains recorded as a failure: four consultations
produced zero completed board submissions. Quiet consultation IDs were not visible
with assessments, and tool-only submissions repeatedly lacked final-field prose.
The subsequent repair made those IDs visible/optional and retained prepared
submissions across the next final response; no earlier purchases were replayed.

Subsequent scripted review reproduced three remaining lifecycle gaps on both the
frozen FRMI source and the current implementation: an intervening tool-only turn
can consume a pending submission notice before its final body arrives, resulting
in an ordinary message without the assessment; board consultations do not acquire
the memory-review guard against later relevant instructions; and a blocked board
consultant does not notify its requester. These did not occur in the completed
three FRMI card handoffs. They remain open findings, distinct from the priority
standardization. Follow-up proposals also remain suggestions without a required
per-proposal disposition; parent acceptance alone does not resolve them.
