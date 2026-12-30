# Bloom v4.2 experimental

Development and integration branch: `cli-v4.2-experimental`, based on the merged
v4.1 reliability and lossless storage changes. The compatible Python package and
CLI remain named `bloom41`. V4.1 and `main` are separate, unchanged branches.

The harness supports configurable persona names. Collaboration guidance uses
relationships such as collaborator, specialist lead, coordinator and parent; the
names shown in role instructions and new profiler exports come from workspace
settings. Ordinary workspaces and evaluations keep Astra, Sol, Terra and Luna:

```sh
PYTHONPATH=src:lib .venv/bin/python -m bloom41.cli --root ./example-workspace init
PYTHONPATH=src:lib .venv/bin/python -m bloom41.cli --root ./example-workspace names
```

Run these from the checkout root. The explicit source path also supports local
worktrees sharing a dependency environment whose editable installation belongs
to another checkout. Keep that shared environment intact; a fresh independent
installation can use the installed `bloom41` command normally.

Alternative names are optional future configuration, not the normal setup. Use
`init --name ROLE=NAME` or, for a stopped workspace, `names --set ROLE=NAME` only
when a different name is wanted. The earlier custom-name FRMI run was an isolated
substitution test; it did not change the defaults.

Names are labels. Routing addresses, role IDs, model aliases and permissions stay
stable. Stop the runner before changing names; the setting appends a naming notice
without rewriting existing requests, sources, messages or cache prefixes. See
[role names](docs/role-names.md) for templates, migration and verification.

The parallel-inquiry workflow builds on H5's research guidance: gather
observable evidence that distinguishes plausible accounts, and retain qualified
findings without overstating causation. It organizes concurrent investigation and
feedback around useful questions using the existing board, findings and messages.
No domain-specific decomposition or agent-per-question rule is introduced.
Two fresh FRMI trials of H5 on runtime `7715373` met its registered behavioral criterion. The
[persistence-screen validation](docs/persistence-screen-validation.md) records all
six trials, measured usage and remaining mechanical limitations. The selected H5
guidance, parallel inquiry/review, profiler scrolling and configurable names are
integrated into this v4.2 branch. The other hypothesis variants remain separate.

New answer-review policies separate the candidate text from the findings snapshot
Sol assessed. New findings still require an explicit current assessment, but an
unchanged answer can be reaffirmed without generating another draft. Changed text
requires a new candidate. Historical task reviewers also receive relevant exact
delivered answers already known to their owner, with receipts, so they can assess
coverage directly. Old policies/candidates retain their recorded behavior; explicit
instruction sync adopts the update for future candidates. See
[parallel inquiry](docs/parallel-inquiry.md) for the mechanism and validation plan.
The [live validation](docs/parallel-inquiry-validation.md) records a nonfinancial
supplied-facts case and a fresh FRMI run: same-candidate assessment against updated
findings worked in both. FRMI answered in 13m25s, retaining the sector and lower-capital
explanations. Cancellation receipts and Safari cleanup remain operational caveats.

Fresh CLI workspaces now review concrete answers before finalizing tasks developed
with a Sol lead. Sol shares a compact findings record; Astra sends the actual draft
and substantive changes; Sol returns an explicit assessment of that revision.
Astra publishes the exact agreed text after consuming the assessment. Research and
progress remain asynchronous, and historical workspaces keep their policy. The
[answer-review protocol](docs/answer-review.md) documents examples and limits.
`--answer-review off` is an explicit fresh-workspace comparison option, not an
implicit fallback when a review fails. The v4.2 profiler has an Answers view for
candidate text, change notes, findings and actual assessment/publication receipts.
The [first live validation](docs/answer-review-validation.md) records a real revision
exchange, its timing and the remaining coverage limitations.

Fresh workspaces also retain responsibility after publication. Astra receives a
purposeful post-delivery review request; its continuation context preserves the
shared findings and open Sol questions with their owners and actual execution
state. Publishing does not accept cards or complete memory commitments. Useful
follow-ups run through the existing board and return ordinary corrections/additions.
The role prompts explain consequential exclusions, historical review and ongoing
ownership with examples, without prescribing a short review or a research deadline.
See [continued inquiry](docs/continued-inquiry.md) for behavior, migration and limits.
The [fresh live validation](docs/continued-inquiry-validation.md) delivered a reviewed
answer in 13m56s and a useful intraday-evidence addendum in 16m42s. Continued work
was real, but coverage remained incomplete, uncached owner input increased, and
three Safari error-page windows required verified operator cleanup.


Investigations can now run through an operational task board. `create_task`
records a question, expectations, priority and authoring checkpoint, then normally
launches its history-preserving worker. Independent cards can launch in one action
batch while the lead keeps investigating. `launch=False` records a backlog lead;
`task_board` reads the board and `update_task` starts, prioritises, accepts, revises,
defers or cancels cards. Parent links retain follow-up lineage without imposing an
all-workers barrier or a new model-slot limit.

New task cards and follow-up proposals use named priorities, highest first:
`critical` (blocks an essential requirement or consequential decision), `high`
(likely to materially change the answer or next decision), `normal` (supporting
investigation, the default), and `low` (optional refinement). Numeric scores and
P-levels are rejected by the updated tools. Priority orders the board; it does
not pause work, impose an execution gate or change message urgency. Frozen older
tools retain their integer contract. Their cards are labeled as legacy scores
and grouped separately, with larger numbers first; no score is silently mapped
to a named level. A lead can explicitly assign a named level after tools sync.
Tool upgrades append their new catalog to history and preserve native prefixes.

An assigned worker uses `consult_task` to revisit either the task-author context
or its own first input. The Terra-free consultant receives current evidence
and later directions, can inspect saved sources, and returns an assessment to the
worker. It cannot edit the board or launch another research tree. `submit_task`
requires the worker to have consumed that assessment and to supply its report in
the final field. The assessment carries its consultation ID; omitting the ID uses
the latest consumed assessment for the current card revision. A tool-only submission
freezes its attachments and requests the next final response, using the existing
message-draft path without another submission call. Revisions and explicit rerouting
cannot silently turn that pending preparation into acceptance. It forwards the original assessment unchanged,
selected evidence and proposed follow-ups. Preliminary messages remain independent.
New turns retain received preparation notices across intervening tool turns or
rejected-message repairs. Each recipient settles independently. New user inputs
stop inheritance into that task while leaving old preparation receipts explicit.
Equivalent repeated preparations retain the whole recipient set. Equivalence
requires matching frozen arguments and attachment payloads; incompatible batches
request an explicit send rather than silently dropping a recipient. Delivery
settles only its own preparations. Explicit new-target redirects settle displaced
preparations after delivery. Unused preparations appear in sender receipts and
make the delivery audit incomplete; new tasks never silently mark old drafts sent.
The present lead has final authority; accepting a scoped investigation does not
assert that its proposed explanation is true.

Task definitions and lead decisions have readable, Git-tracked Markdown views in
`memory/L1/board/`. The append-only journal remains authoritative; ordinary file
edits cannot bypass board transitions. New board views append to context rather
than rewriting inherited prefixes. Revisions preserve their history and invalidate
stale consultations. Report delivery and consumption are separate receipts. A
reportless consultation/worker retirement requests its missing handoff; recovery
of submission bookkeeping uses an existing delivery receipt without resending it.
New cards also recover idle ordinary reports that never became submissions: one
direct worker check asks for a reviewed handoff or concrete remaining work, followed
by one lead escalation if it stays idle and unsubmitted. A consumed reviewed
submission with no decision gets one lead check. These checks wait for actual
in-flight work and assessments, are recorded per revision/generation, and never
accept findings automatically or create polling loops. Ignored checks remain in
CLI status and produce a nonzero idle-run result. Historical cards keep their policy.
The [boundary validation](docs/v42-boundary-validation.md) records the focused
regressions, real Safari timeout/cancellation checks and fresh FRMI outcome.

Model calls use durable workspace/owner cache affinity. A persistent owner and
its forks share the cache session while retaining separate actor thread IDs;
these IDs do not grant tool or filesystem access. The Codex adapter sends both
session/thread headers and a stable cache key, and reuses an HTTP connection pool
scoped to the authenticated account. Shutdown closes the pool after pending work
settles. Existing purchase receipts retain their original routing and are never
repurchased to adopt this policy.

The executable-batch interface pins its initial native instructions and tool
envelope. Owner tool-catalog edits and explicitly synced role-contract updates
append developer messages to the retained history, as branch capabilities and
memory changes already do. New user directions remain ordinary appended messages.
Runtime tool permissions remain authoritative. Changing the native `explain_self`
schema itself requires restoring the pinned envelope or starting a new workspace;
it cannot silently rewrite the existing native prefix. Deliberate compaction and
post-answer working views retain their existing context-replacement policies.

`scripts/benchmark_cache.py` is an explicitly paid, twelve-request cache probe:
two counterbalanced pairs per arm, each with a parent, response-inclusive fork
and appended-instruction continuation. Both arms pool HTTP connections; only the
affinity headers/key differ. It executes no tools or browser operations and
retains every purchase outcome. Prefix equality alone does not establish a cache
hit; inspect the provider's actual usage in its output report.

Search discovery preserves Google's opaque `/goto` and `/url` result links for
normal Safari navigation, and unwraps explicitly supplied HTTP(S) destinations.
Google navigation links, unsupported schemes, embedded credentials and hidden
results remain excluded. Discovery records retain extraction diagnostics.
An unrecognized/blocked search page reports `discovery_failed`; a page explicitly
reporting no matches returns `no_results`. Empty extraction is no longer presented
as successful discovery. Earlier useful candidates survive a later page failure.
Tab navigation follows those redirect hops and claims a committed destination
when native and document URLs agree, even while it is loading. Ownership and
capture readiness are separate. It checks URL stability during the settling interval,
and retries only a transient read failure during document commit, within the
original deadline. An in-flight state read drains its ownership receipt on timeout
or cancellation so cleanup can release that exact document. It never reissues an
accepted navigation or adopts a foreign
lease. Timeout/cancellation and genuinely changed windows remain explicit.

V4.2 adds rebuildable branch/turn/task/entity metadata and FTS over original
contributions, without indexing repeated model-input histories or opaque images.
Unavailable archived text is marked explicitly while metadata remains usable.
Historical runtime inputs remain immutable.

`fork_self` can select a completed historical checkpoint and include its exact
response plus immediate native call acknowledgments. Later asynchronous results
remain separate evidence. Native instruction/tool prefixes are retained. A
Terra-free fork receives useful inputs directly; `finish_branch` explicitly ends
a temporary assignment once jobs and reports settle. Ordinary final messages do
not end a branch, and a genuinely new message can reactivate it. Leaf workers may
create one ancestral checkpoint audit, not recursively delegate new work.
New explicit historical forks must return an assessment before retirement. A
blocked check informs its parent without automatically repeating its purchase.
Known failed deliveries remain failed receipts; after their notices are consumed,
a corrected report can settle the branch. Uncertain deliveries still block retirement.

Continuous Astra is guided to consult an earlier task-framing checkpoint once a
developing answer exists. The reviewer compares that account and the actual
investigation with the original purpose, returning useful objections to current
Astra while work continues. This is general guidance, not a domain checklist or
a gate delaying an initial user answer. Current Astra decides how to use the feedback.

Fresh CLI workspaces record an `astra` message-note policy. Alongside tool-batch
`explain_self` notes, substantive Astra message-only responses supply an
`explain_self: |` string in their final-message YAML header, with the actual body
after the closing delimiter. Both are recorded from one response. Missing notes
or note-only headers retain the authored text and request an explicit repair;
empty parking remains valid. Notes record public observations and decision purpose,
not proof that the investigation was adequate. `--message-notes tools-only` selects
the earlier contract at workspace creation. Existing workspaces retain their
recorded or legacy policy, and historical turns are never reinterpreted.
The [fresh FRMI validation](docs/v42-astra-review-validation.md) exercised this
review and note policy. It improved timing and exposed a useful wording correction,
but still lost a received first-day sector comparison during final synthesis.

Accepted memory supports plain Markdown under `entities/`, `L1/`, `L2/` and `L3/`,
plus legacy `L0.md`/`L1.md`. Exact patches and whole-file edits retain actual editor,
previous revision and authoring turn. Immutable accepted objects own recovery;
private Git mirrors are written on edits, never consulted on ordinary reads.

`review_task` freezes an L1 proposal and starts a historical reviewer from
the task definition's checkpoint. It returns an ordinary assessment to the current
owner; it cannot edit memory, execute commands, fork again or message the user.
The owner can apply the exact proposal using `edit_file(review_id=...)` after
consuming the report. Task completion/cancellation/supersession requires this
review reference. Changed revisions, substituted proposals and later relevant
instructions reject stale applications. Active working notes remain editable;
the model chooses meaningful revisions to review. A receipt proves review/delivery
and version consistency, not that the reviewer's semantic judgment was correct.

Model-facing memory is Markdown: identity/current notes plus readable task,
entity and lesson indexes. New accepted content appends only when it differs
from what is actually retained. Historical audits keep their original memory
view and receive new facts explicitly. Recent/reboot projections retain verbatim
instructions and exchanges, active definitions and trace handles; they do not
copy recent dialogue alongside already-retained native history.

`trace_tree`, `trace_search` and `trace_read` inspect saved work without inference.
Own raw traces remain retrievable as exact artifacts. Astra can inspect Sol
operational projections; private profiles/native requests are not cross-owner
trace results. `recall_memory` combines local full-text hits with parallel,
stateless Luna catalog selection. Completed selections reuse exact scoped corpus
versions rather than a changing journal counter. Each selector has a 45-second
wall deadline and no recall-specific output-token cap; failures retain their
purchase receipts and return partial coverage without automatic retries. Full
selected content is returned unless the actual remaining context budget requires
explicitly listed omissions. Retrieved output is not recursively reindexed.

Optional `--shadow-threshold 350000` starts a background context handover near
that working-input size; the configured window remains 1M. A fresh deterministic
view retains identity, current task definitions, recent verbatim exchanges and
trace references. An owner-profile probe and an old-context alignment check assess
continuity. Both retain the native tool catalog, but their outputs cannot dispatch
actions. Normal work continues. Promotion waits for an idle turn boundary, catches
up exact new history/memory/delivery receipts and atomically replaces only the
working snapshot. Refusal, timeout or a changed context generation keeps the old
view. This is initially opt-in; threshold 0 retains existing compaction. Stable
prefixes permit cache reuse; they do not guarantee provider cache credits.

Existing agents retain their seeded tools/contracts until explicitly upgraded:

```sh
bloom41 --root WORKSPACE tools sync --dry-run
bloom41 --root WORKSPACE tools sync --update-instructions
```

Sync requires a stopped runner and settled effects. It adds new tools, updates
recognized bundled versions, preserves custom files, and optionally adopts an
unmodified role contract at a recorded context boundary. Historical requests,
branch checkpoints and tool-job copies stay exact. Interrupted sync resumes from
its saved plan before a runner can start. `tools sync astra` selects one owner.
The bundled-version manifest also works in installed packages/shallow checkouts;
maintainers refresh it with `scripts/update_bundle_history.py` after bundle edits.

See [the v4.2 design and test plan](docs/v42-memory.md) for boundaries, staged
verification and current limitations, and [the initial validation](docs/v42-validation.md)
for the live review/recall/handover results and actual cache usage.

Explanation receipts expose their exact turn checkpoint. Pending inbox reviews
describe the selected batch's task; an Astra answer does not mark a specialist's
assignment answered. Every declared send attempt retains its own failure receipt,
including malformed later sends. Turn preparation reuses the context's saved
request object instead of repeatedly decompressing it.

Inbox timing reviews include the latest received user/owner instruction, its
original request, the owner's latest sent message and whether an answer followed
that instruction. A requested recap can need delivery even when its facts repeat
an earlier answer. These are context facts; existing per-batch task selection and
deliver/stage behavior remain unchanged. Recovery notices retain the inspected
turn's origin rather than becoming a new task.

Ordinary turns and post-answer continuations use the same frozen identity/memory
base. Changed accepted memory files append at the next normal input boundary;
only files differing from the actual retained view are included. Forks keep the
exact parent prefix and receive subsequent owner updates by the same mechanism.
Compaction sees those updates and adopts them without rewriting prior requests.

New executable-batch forks keep their parent's request instructions and inherited
native input intact. Their reduced action capabilities and later tool-definition
changes append to context instead of rewriting the inherited catalog. Runtime
permissions still prevent leaf forks and persistent-agent creation. Historical
forks keep their original catalog policy. Exact prefix preservation is verified
offline; actual provider cache credits require a separate controlled measurement.

Safari failures quarantine the affected capture window while healthy windows keep
serving pages. Waiting callers resume when surviving slots become free, or fail
explicitly when no usable window remains. A rejected reset can retry the exact
HTTP-root spelling with a trailing slash, using the same native anchor, layout,
lease and URL checks; arbitrary redirects and foreign leases remain protected.
Known Safari error pages are reported promptly as failed captures. Cleanup still
preserves genuinely modified windows and reports that limitation explicitly.
Short pages also retain their native image at document end, where the old fixed
bottom margin requested an impossible extra scroll and discarded the whole image.
Coverage records explicitly mark native rounded corners when they must be included.

New turns record outgoing delivery intentions before launching sends. Subsequent
inputs show concise receipt updates—pending, delivered, failed, cancelled or
uncertain—without repeating authored prose or waking an agent to acknowledge them.
Detailed receipts live in the author's `outbound/receipts/`. `deliveries --audit`
checks those intentions against actual message receipts, including suppressed
finals that created no tool job; a completed model/tool alone does not prove delivery.
An explicitly failed send does not silently reroute its body to the default recipient.
Historical turns remain unchanged and are outside this new ledger's coverage.

New turns treat urgent input as attention, without cancelling an in-flight
decision's outgoing messages or queued tools. Explicit supersession names recorded
turn/task IDs and a reason, and is accepted only from the user or recipient's
authorized owner. For example, `post 'Stop this investigation' --to sol-markets
--supersede-task frmi-question` revokes that recipient's unstarted effects for the
named task. Agent messages can carry `supersedes: {tasks: [ID], reason: ...}` in
their final-field header. Already-started effects retain their receipts and use
the ordinary explicit job-cancellation path. New unrelated questions and peer
reviews do not implicitly cancel earlier work. Historical prepared turns retain
their recorded/legacy policy; no old missing message is automatically replayed.

If a new user instruction arrives alongside earlier results, the latest user
message sets the task for that turn, including the objective sent to readers.
An explicit origin on that instruction is preserved. Without a user message,
the latest assignment from the agent’s owner with an origin takes precedence
over background results. Other turns keep the first inherited origin or fall
back to the first input ID. All inputs remain in order with their original
metadata. A batch still has one active objective. Prepared turns and pending
timing reviews retain their recorded choices across restart.

Astra and Sol's stopping guidance now keeps consequential unanswered parts of the
user's question owned. A completed fork assignment does not settle the broader
question: an unsuccessful approach prompts reconsideration and a useful next lead.
Evidence and user priorities determine readiness, with honest uncertainty and actual
resource constraints preserved. Efficiency means avoiding duplicated work and
unnecessary coordination, without inventing a delivery deadline. This replaces the
previous secondary-check/delivery framing; it adds no domain checklist, research
quota or completion gate.

The fresh `e3aa9ec` FRMI trial showed continued investigation: Astra attempted a
benchmark check after her fork's browser failures, and Sol pursued alternate public-file
retrieval and new chronology work. Three user addenda incorporated land-lease risk,
lower construction-capital requirements and stronger Amazon reporting. The November 11
sector explanation remained absent; the run does **not** establish that premature closure is fixed.
The initial answer arrived in **5m34s**, with additions at **6m19s, 8m42s and 11m51s**;
CLI exit was **2 at 11m52s**. A single tab-reset failure disabled the browser pool,
producing **36 failed captures among 58 source records** and an automatic cleanup
exception. After the run, operator review confirmed the same requested article with
added query parameters; the existing ownership guards allowed the task window to be
reclaimed and closed, preserving two unrelated windows and the original failures.
No browser implementation changed in this trial.

All **244 model requests completed**; **260 tools completed and two extraction tools
failed**, with no unsettled receipts. **35 focused tests** and exact fresh-profile/
restart checks passed; the updated roles reached all **99 actual Astra/Sol requests**.
Presentation, routing, relay, timing-controller and answer-copy audits passed, with
**zero repeated automatic source characters**. Browser failure materially limits the
quality comparison, and one observational rollout cannot isolate prompt causality.
Trial: `local-20261214_082033_222654`; no selective repeat or operator semantic steering.

Compaction and answer-continuation prefixes now use strict reference-only attachment
rendering, with shared reference tracking across their retained messages. Full-reading
flags can no longer override that mode. Exact message bodies, original evidence and
access grants remain intact; ordinary selected reviews still expand their evidence.
All 420 offline tests pass. A memory-only replay of the recorded failure reduces
the retained prefix from 205,582 to 8,849 tokens and removes all 315 automatic
overlap findings across the three affected inputs, while retaining all ten
authored messages, the exact approved memo and 89 retrievable references. Original
requests/audits remain unchanged. The fresh FRMI run on `415adcf` answered in
**7m40s** and exited 0 in **8m55s**. All **228 model requests and 251 tool jobs**
completed. The unchanged evidence audit found **zero repeated automatic source
characters across 63 Astra/Sol requests**. One actual answer-continuation prefix
retained its two authored messages and seven readable attachment references without
expanding old evidence. This run did not trigger compaction; the recorded replay
and forced regression provide direct coverage of that path. Routing, activity,
relay, timing-controller, answer-copy and browser-cleanup checks passed. All 108
page leases released, six owned windows closed, and two unrelated windows remained.
The answer retained the lower-construction-capital explanation but left November 11
unresolved. No CoreWeave/CRWV mention was present in its final input; the only such
mention among 95 saved readings was an unrelated later stock-list title. Prompts,
models and research tools were unchanged. One rollout is not a causal speed or
answer-quality estimate. Trial: `local-20261214_064937_901551`.

The default Safari tab pool now gives each of its six active pages a reusable
capture window. Loading capacity remains six; `--browser-windows` can select a
smaller pool. Turn/job state queries incrementally read new indexed events and
return defensive copies, keeping journal authority and rebuild recovery intact.
All 416 offline tests pass. In the retained-history native fixture, two windows took
**119.67s before → 20.39s after** the scheduler fix; six reusable windows took 22.41s,
including their extra initial setup. Full source text hashes, image coverage and
owned cleanup passed. Native scrollbar appearance differed between some images.
`scripts/benchmark_browser.py --history-workspace WORKSPACE` exercises that read-only
lookup load, rather than measuring only an otherwise-idle browser.

The same-prefix AVGO repeat on `17e7ddd` answered in **10m36s**, added a source
qualification at **12m04s**, and exited 0 at **12m15s**, versus 22m43s/24m35s for
the previous two-window trial. Median content-page queue wait fell **131.0s → 43.4s**,
slot occupancy **78.0s → 20.4s**, and native caller latency **2.52s → 0.87s**.
The per-window capture-lock wait became negligible. The new run produced 84 source
records versus 81 and used 187 model requests versus 234. All **187 model requests
and 212 tool jobs completed**, with no failed/uncertain receipts. All 99 opened tab
leases were released; six owned windows closed and two preexisting windows remained.
Profiles, efforts, source/image handling and analytical prompts were unchanged.
Research/provider variation still prevents a controlled whole-answer speed claim.

The answer retained the November 11 CoreWeave backdrop and lower-capital mechanism.
The exact answer reached Sol, whose useful review produced an addendum. Continuity,
routing, investigation-relay and controller audits passed. **The evidence-presentation
audit failed after an existing Sol compaction:** 175,034 source characters repeated
inside each of three later Sol inputs (315 overlap observations total), all after
the first user answer. The original audit and requests remain preserved; the
compaction implementation was unchanged in that browser work. The later strict
reference-only fix and its separate verification are described above.
The trial is `local-20261213_200605_111328`; the old FRMI prefix was verified unchanged.

Browser capture now records page phases and native-command timing metadata without
retaining duplicate DOM payloads. Image strips use the available viewport with
explicit contiguous coverage and a bottom-corner margin. Tab navigation, ownership
claiming, release and final text refresh can overlap another tab's visible capture;
selection, resize and screenshots retain the per-window mutex and native lease
checks. Observed window clamps and sticky-header offsets are reused only after
checking the current geometry. All 410 offline tests pass. On the fixed six-page
native fixture, optimized tabs took **19.12s / 107 native calls**, versus original
tabs at **30.29s / 169 calls** and original windows at **34.24s / 156 calls**.
Full source text matched byte-for-byte; lazy content, tables, native-image ranges
and owned cleanup passed. Optimized windows took 18.67s, slightly faster than tabs
on this fixture. These single measurements isolate local capture overhead, not
real-site or model latency. Native queued-page cancellation, promotion and active
job cleanup also passed.

The AVGO repeat restored the exact pre-AVGO FRMI state and excluded the earlier
AVGO answer. It answered in **22m43s**, versus **21m09s** before, added a useful
financing-attribution clarification at **24m30s**, and exited 0 at **24m35s**
(previously 25m30s). It retained the November 11 CoreWeave/AI-sector backdrop and
Fermi's customer-built-facilities/lower-capital explanation. The identical answer
reached Sol for review, which returned useful feedback. The 21,783 original
immutable files verified unchanged; continuity, relay, routing, evidence and
controller audits passed.

This is **not an end-to-end answer-speed improvement**. Median content-page queue
wait fell from 147.7s to 131.0s, but slot occupancy rose from 75.4s to 78.0s.
Maximum page queue wait was 538.4s versus 598.7s. The two-window pool added a median
27.1s capture-lock wait. Native commands had 2.52s median caller-observed latency
against 0.17s execution and 0.20s native queue timing; these overlapping measures
are not additive. A read-only reproduction of the scheduler's repeated full
turn-state scans took 3.51s for two lookups across each of 12 scopes. This identifies
additional synchronous scheduler work to investigate, not a measured attribution
of the entire browser delay. No scheduler/Terra change was included in this trial.

The repeat used 24 browser operations and 81 source records, versus 28 and 99.
Two candidate promotions and four queued-page cancellations were exercised live;
late-admission rejection is covered by focused tests, not observed in this run.
All 94 opened tab leases were released and both owned windows closed, preserving
two preexisting windows. All **234 model requests have terminal receipts**: 233
completed and one reader deliberately cancelled with its owning search. Tools
ended as 228 completed, two cancelled and two uncertain cancellation receipts;
those uncertainties remain preserved. There were no receipt replays or operator
inference recovery. Research/provider variation prevents a causal whole-run speed
claim. This run is `local-20261213_190440_427986`, frozen source `e86cb88`.

Searches expose multi-page candidates as non-waking availability updates. The
standalone `browser_pages` tool lists this identity's live pages and can promote or
cancel its queued page IDs. Other identities, running pages and captures joined by
another request are preserved. Controls have durable intent/result receipts.
Admission checks a conservative duration estimate against the operation's remaining
deadline; skipped/cancelled candidates remain explicit in incomplete results.
`scripts/benchmark_browser.py` compares fixed local documents with full text,
native-image coverage, lazy content and owned-window cleanup, without model calls.

The original AVGO follow-up then continued the successful `1edc62b` FRMI
workspace in place. Astra and Sol retained the exact prior answer, native histories
and evidence; 21,783 earlier immutable event/object files verified unchanged.
The **21m09s** answer reused five FRMI readings, retaining the November 11 sector
backdrop and lower-capital explanation while distinguishing shared sector conditions
from separate company catalysts. A substantive late update produced a **25m22s**
addendum; the CLI exited **0 at 25m30s**. All **246 new model requests completed**,
all 251 new tool jobs are terminal (249 completed/two cancelled), and all 113 newly
owned Safari windows closed. Relay, routing, evidence and controller audits passed.

Delivery still cost extra turns: the missing-body notices arrived separately, and
Sol received identical answer prose **59 seconds after the user**, with a different
addressing header. This was not a same-turn/full-message copy. One leaf-directed send
preparation remained unused. Performance also remains expensive: **13.72M input
tokens**, 99 captures, and a **9m59s** maximum browser-page queue wait. No source,
prompt or recovery changes were made during this continuation.

An unchanged-source repeat of `1edc62b` did **not** reproduce both target
explanations. Its **8m17s** initial answer retained the lower-capital mechanism but
omitted the November 11 sector/CoreWeave backdrop. Sol caught a different omission
and Astra added depressed-price-base context at **9m19s**. The research plan focused
on company news and positioning; its macro check covered November 13, and Astra
explicitly accepted November 11 as unattributed. The text audit found no CoreWeave
finding in the 112 saved readings or Astra's answer input. The earlier success is
not a consistent quality result yet.

The repeat used the exact same archive/prompts/settings with a fresh workspace.
Relay, ordering, routing, evidence and cleanup checks passed. **289 model calls
completed and one Terra timing call failed with provider 504**; its first fallback
delivered normally, but a later timing review remained undecided at shutdown.
The controller audit failed and the CLI exited **2 at 10m35s**. All tool jobs are
terminal and all 130 owned Safari windows closed. The failure record and both
answers are retained; no recovery, prompt change or selective rerun was performed.

Investigation-trace relays now preserve shared parent/peer steps through a drafting
fork, using their original identities/revisions and per-recipient deduplication.
The investigation update appears immediately after the authored body, ahead of bulk
evidence. Reporting guidance favors concrete synthesis questions and changed
conclusions/assumptions rather than routine restated drafts, retaining useful detail.
Forty-two focused offline checks pass. An in-memory replay restores all fourteen
notes lost in the preceding run without changing its records.

The fresh FRMI run on `1edc62b` answered in **10m45s** and exited 0 in **12m46s**.
It retained both the November 11 CoreWeave/AI-sector backdrop and the lower
construction-capital explanation. All **292 model requests completed**; **306 tool
jobs completed and four were cancelled**, with none unfinished. All 118 owned
Safari windows closed. The exact answer reached Sol for an empty 19.2-second review.

Astra received all 37 Sol notes that had been shared upstream before its answer;
five optional short-interest notes were first reported afterward. The new coverage
audit found no relay losses across 26 messages, including four parent/peer relays,
and all 346 observed investigation blocks precede bulk evidence. This run chose
two investigation leaves and no drafting leaf; the historical replay and focused
tests cover the exact previously broken drafting path. Presentation and routing
checks passed, with three body-repair turns and no unused prepared sends.

The answer was 64 seconds later than the prior run and input volume rose from
5.16M to 6.96M tokens. More research and provider variation prevent a causal speed
claim. Coverage improved in this rollout; lower latency, lower token use and useful
post-answer feedback are not established. Optional short-interest work accounted
for the remaining post-answer tail. The alias/CSV redesign remains separate.

The current profiles ask Astra to copy its initial user answer to the Sol lead
for concurrent omission/correction review. User delivery proceeds independently.
The runtime now recovers destinations from the missing-body notices actually
received by the sender, including single sends, split arrivals and prepared
attachments. An absent header no longer replaces those destinations with the
parent fallback. Explicit new routing and new user directions take precedence;
ambiguous repair batches request an address. The decision is frozen before sends,
and only delivered same-question drafts are marked used. Outgoing `reply_to`
identifies the actual sender. Sixty-eight focused offline checks pass, and replay
of all eight historical repair cases corrects all five wrong destinations.

The fresh routing trial on `57a5bae` answered in **9m41s** and exited 0 in **10m05s**:
**238 completed model requests, 264 completed tool jobs and 5.16M input tokens**,
with no failures or unsettled receipts. All eleven repair responses with final
bodies reached their recorded recipients; fifteen draft intents resolved. Two
preparations remained unused after tools-only responses, and are not counted as
delivered. All 87 owned Safari windows closed; two preexisting windows remained.

The exact answer reached Sol for a 19.4-second review, which completed empty.
The answer retained the lower construction-capital explanation and again omitted
the November 11 sector backdrop. This verifies transport recovery, not improved
coverage or useful peer feedback. The answer was 49.6 seconds later than the prior
run; research choices and provider timings make this observational, not causal.
The latest context audit proposes compact operational aliases/headers/status rows;
those format changes remain offline estimates, not installed runtime behavior.

The preceding FRMI E2E on `8db49cc` exercised only the answer-copy recovery path: Astra first issued two
bodyless sends, then supplied a plain final. The exact answer reached Sol at
**8m49s** and the user at **8m51s**. Sol consumed it in a **21.2-second** turn that
completed normally with empty final text and no tools. The CLI exited 0 at
**9m14s**, with **249 completed model requests, 257 completed tool jobs and 4.54M
input tokens**; no model/tool failures or unsettled receipts remained.

Delivery is verified; useful peer feedback is not demonstrated by this rollout.
The answer retained the customer-built-data-centers/lower-capital explanation but
omitted the November 11 broader rebound. Sol's actual review input contained both
the exact answer and Astra's earlier day-one QQQ rebound note, together with the
omission-review guidance. It sent no feedback or addendum. This was an empty
completed response, not a timeout or interrupted provider response. The original
answer and evidence are preserved for inspection.

The preceding prompt-only run answered in 9m25s and exited in 11m01s using 248
requests, but lost the intended peer copy during missing-body repair. Research and
provider variation mean the timing difference is observational, not a causal
speedup estimate. Runtime views now separate the earlier operator pause from CLI
execution while preserving every original event and timestamp in the full ledger.

The preceding prompt trial emphasizes reciprocal collaboration: Astra gives Sol's
observations sustained attention and time, develops promising ideas with it, and
engages with useful disagreement. Sol is encouraged to contribute its own judgment
when feedback overlooks evidence or dismisses a question too early. This tunes the
existing role wording; the core runtime, tools, permissions and model settings are
unchanged.

The fresh FRMI trial on `1904f61` delivered in **11m05s** and exited 0 in **13m13s**,
using **345 model requests and 8.19M input tokens**, versus 227 and 4.09M in the
preceding 10m49s answer. Astra created a complementary market/sector fork at 1m38s;
Sol retained three investigation/drafting leaves. Their exchange developed the
customer-built-data-centers/lower-capital mechanism and a distinction between the
positive November 11 peer rebound and the negative full-window comparison.

The final answer clearly restored the construction-capital explanation with primary
support and contractual qualifications. It still omitted the November 11 peer
rebound despite that evidence and Astra's own explanation being present in its
final input. A CoreWeave-specific cause was not established. This is a partial
improvement in one observational rollout: more substantive complementary work and
a better economic explanation, with continued synthesis loss and nearly twice
the input tokens. No general causal or efficiency claim follows from this run.

All 345 model purchases have terminal receipts: 343 completed and two reader
repetition-guard failures with uncertainty retained. 332 tool jobs completed and
four file/PDF handling attempts failed; none remained unfinished. Receipt,
activity, selected-review, controller, handoff and presentation audits passed.
108 of 109 owned Safari windows closed automatically. One error-page/tab-URL
mismatch required an identity-checked post-run close; its original failure record
is preserved. An untracked window remained untouched. The run is
`local-20261213_093950_389486`; no inference recovery or semantic steering was used.

Astra's role guidance now emphasizes active understanding of Sol's developing work:
interpreting the underlying evidence, following useful connections and implications,
and investigating promising questions directly or with her own forks. Coordination
applies to specific checks, leaving room for another angle on the same task. Sol
retains the bulk investigation. This is general prompt guidance, with no required
fork count or new review workflow.

A fresh FRMI E2E on `c5defb6` delivered in **10m49s** and exited 0 in **10m51s**,
using **227 requests and 4.09M input tokens**, versus 277 and 5.99M in the previous
11m37s answer. Astra made one search and six saved-source/reading opens, versus
zero and two; it created no forks in either run. Its own filing review contributed
the liquidity/dilution/project-debt interpretation and a cash-versus-capex contrast
to Sol's developing work. Sol used three leaf forks, versus four previously.

The answer-quality result is mixed. It kept contractual qualifications and the
funding mechanism, and explicitly qualified the late-session Amazon report. It
still missed the November 11 sector explanation and omitted the prior answer's
explicit customer-built-facilities/lower-construction-capital mechanism. Astra's
own cash/capex comparison also disappeared from the final answer. Relevant source
text was present in its final input. More direct investigation therefore did not
establish a better final explanation. This is one observational trial with differing
research choices, not a causal speed or general quality claim.

All 227 requests have terminal receipts: 226 completed and one reader stopped by
the repetition safeguard, with uncertainty retained. All 244 tool jobs completed;
all 96 owned Safari windows closed and the preexisting window remained. Receipt,
activity, selected-review, controller, handoff and source-presentation audits
passed. No operator recovery or semantic steering was used. The run is
`local-20261213_081307_533712`; source and prior recordings remain preserved.
Fresh FRMI E2E is now the default after harness, bundled-tool or role-prompt changes
unless the user explicitly asks to skip it.

The `v41-used-evidence-view` trial adds an opt-in presentation for fresh workspaces:
`--evidence-view used-markdown`. It shows discoveries briefly and automatically
attaches complete saved readings that an owner/fork opened or referenced to peer
updates. Markdown views retain questions, selected quotations, surrounding context
and qualifications; source ranges already present in the recipient's actual working
context are reused. Original JSON, source bytes and audit records remain intact.
Direct web reads without a completed reading forward their exact saved page instead.
Reader and file-tool line numbers use one stable index; `↪` marks a display wrap
without a source newline (two tokens in the bundled tokenizer). Existing workspaces
keep their recorded presentation. That trial kept the research role prompts unchanged.
All 370 offline tests passed, including CLI initialization and repeated report
delivery. A retained-reading replay delivered the previously missed capital detail
to Astra automatically, with its question and qualifications, in 1,444 text tokens
and no additional reader call. An initial live trial exposed a report-key collision;
it was stopped, preserved separately, and fixed with a regression before the fresh
evaluation below. It is not an answer-quality comparison.

The fresh original-question FRMI trial `local-20261213_065102_939040`, frozen as
`270b84e+snapshot-6498c498effa` before a commit, answered in **11m37s** and exited 0
in **12m55s**. It restored the explicit customer-built-facilities / lower capital
requirement explanation, distinguishing the previously announced strategy from
November's specific customer commitments. Contract and funding qualifications
remained. It still missed the November 11 CoreWeave/sector backdrop.

That narrow analytical improvement came with higher cost: **277 requests and
5.99M input tokens**, versus 179 and 3.40M in the prior 9m01s answer. The trial made
30 searches and 116 captures, versus 17 and 72. Astra's final input estimate was
79.6k tokens, including 50.0k evidence-view text tokens and 52 complete readings.
Live presentation audits checked 72 Astra/Sol requests with no repeated source
ranges in automatic handoffs or missing reading questions/qualifications. All 277
model requests have terminal receipts (276 completed, one cancelled reader); two
cancelled parent/child tool receipts retain uncertainty. All 126 owned Safari
windows closed and the preexisting window remained. Receipt, activity, selected
review, timing-controller and handoff audits passed; no operator recovery was used.

This preserves an opt-in experiment, not a default change or an efficiency claim.
Research choices differed, and Sol also described the mechanism in its authored
handoff: one rollout cannot attribute the better wording to automatic forwarding
alone. The source-range audit does not equate different captures or interpretations.

New owner/fork turns now continue after a settled action batch when every result
is quiet **or Terra has actually staged every normal callback**, no final message
was sent, and `explain_self.wait` was not set to true. This closes a handoff gap:
a cancellation-only callback could be marked notified, then staged, leaving its
sender with no opportunity to send a ready report. Notification intent is no
longer treated as proof of an owner wake.

The scheduler waits for pending timing reviews and settled notification receipts.
Ordinary delivery, new material inputs, explicit waits and already-sent messages
keep their existing paths. One durable continuation returns to the same identity;
it does not replay actions or wait for unrelated jobs. Historical turns retain
their recorded policy. Research role prompts are unchanged.

All **354 offline tests passed**, including staged/delivered callbacks, failed results,
explicit parking, historical turns, restart and leaf-to-lead handoff. The exact
cancellation envelope from the stranded FRMI fork was replayed in an isolated
fixture: one cancellation, one continuation and one scripted report reached its
lead, retaining the uncertain result. Both retained FRMI plan-only action envelopes
were also replayed in isolated fixtures: each edit executed once, one continuation
was issued, and a scripted final reply was delivered without another peer message.
The steering export includes the exact runtime reminder. Those offline checks made
no external model or browser calls.

A fresh FRMI run on `7478fbd`, with unchanged research role prompts, delivered in
**9m01s** and finished in **9m02s**, versus the preceding 10m46s answer. It used
**179 requests and 3.40M input tokens** (previously 196 and 3.92M). 178 requests
completed; one Terra timing review ended with a provider 504 and retained
uncertainty. Its queue failed open, but the retained blocked controller makes the
CLI exit 2. No operator recovery was used. All 206 tool jobs completed and all 73
owned Safari windows closed (71 page records plus two replacement windows); the
preexisting window remained. Receipt, 173 native activity-view, 290 selected-review
and 52 timing-controller audits passed.

Both research forks' final reports were consumed by Sol; Astra consumed the draft
and final Sol handoff before answering. Two quiet continuations resumed useful
handoffs, including the company investigator's completion report. **No staged-result
continuation was needed in this run**: its direct validation remains the offline
cancellation replay and regression tests. The answer still missed the November 11
CoreWeave/AI-sector backdrop and omitted the previous explicit customer-built-data-center /
lower construction-capital comparison. It retained the main customer/funding story
and contractual qualifications. This is an observed delivery and timing result,
not evidence that handoff alone fixes investigation scope or analytical coverage.

A fresh FRMI E2E on `d336fa5` delivered in **10m46s** and exited 0 in **10m47s**,
with **196 model requests** (194 completed and two cancelled reader attempts).
All 80 owned windows closed; receipt, 177 native activity-view, 146 selected-review
and 55 timing-controller audits passed. Three cancelled parent/child tool receipts
retain uncertainty. Input was **3.92M tokens**, versus 4.19M in the previous 9m29s
repeat. The run made 18 searches and 77 capture records.

Astra sent a final message after checking the original filing; it did not emit a
plan-only ending. **No automatic continuation was triggered**, so the live run
demonstrates delivery but does not exercise the fallback. The two offline retained
ending replays remain its direct validation. No semantic steering or operator
recovery was used. The answer restored the explicit customer-built-data-center /
lower construction-capital explanation and careful cash-receipt wording. It still
left November 11 unattributed and omitted the known CoreWeave/AI-sector backdrop
and detailed year-end site risk. This is one observed rollout, not a reliability
or causal speed claim. The historical runs below predate the fix.

An explicitly requested fresh repeat on the **identical `64b621a` source archive**
delivered an FRMI answer in **9m29s** and exited 0 in **9m30s**. All **209 model
requests and 215 tool jobs completed**; input was **4.19M tokens**, with 20 searches,
75 capture records and all 85 owned windows closed. Receipt, 231 native activity
views, 253 selected-review observations and 67 timing decisions passed their audits.

The completion hazard nevertheless recurred: Astra emitted another quiet plan-only
turn with no final message. This time a separate Sol follow-up was already waiting,
so Astra received a new turn and sent its answer. The run demonstrates successful
delivery with that queued input, not a repaired completion boundary. No prompt,
runtime change, operator recovery, answer hint or prior evidence seed was used.

The delivered answer retained the main customer/funding story and contractual
qualifications, but omitted the first attempt's CoreWeave/AI-sector backdrop,
explicit customer-built-data-center capital comparison and year-end site deadline.
The original filing risk was available, and the saved Stocktwits reading already
said the customer was expected to build its own data centers. A separate attempt
to download official remarks failed because the sandbox denied OpenSSL's config
file; two calculation commands also initially used unavailable `python`. These
were nonzero shell results inside completed jobs. The smaller, faster investigation
did not retain the first handoff's explanatory coverage, and one successful repeat
does not establish reliability. Both recordings and the failed run below remain.

The constructive Astra prompt was tested on a fresh six-window FRMI run at
`64b621a`. **The E2E did not deliver a user answer.** After **17m25s**, Astra's last
provider response contained only an `explain_self` batch that quietly edited its
plan to say the answer was delivered. It emitted no final-field message. The
successful `notify=false` edit created no continuation, and the non-watch CLI
exited 0 on quiescence without checking whether the user had received an answer.
No operator recovery or semantic steering was applied. This delivery boundary is
unresolved; a successful process exit is not proof of task completion.

The investigation nevertheless produced a stronger Sol handoff: it included the
November 11 AI/CoreWeave backdrop, customer-built data centers and their reduced
construction capital burden, and unsigned-lease/year-end site risks. Astra read primary
remarks, explicitly asked to center the capital-allocation mechanism, and requested
a bounded check of a conflicting funding headline visible in the activity timeline.
These are observed constructive-review behaviors, not validated final-answer
quality or a causal prompt improvement. Models, other role prompts and runtime
limits were unchanged. The preceding clean trial below answered in 6m14s; this run
has no answer latency to compare.

All **341 model requests have terminal receipts**: 338 completed and three reader
attempts failed (two cancelled searches; one repetition guard followed by a
successful corrective attempt). Four cancelled parent/child tool receipts retain
uncertainty; two ordinary tool calls failed on a missing local PDF and a non-unique
plan edit. All 135 task-owned windows closed. Receipt, 444 native activity-view,
selected-review and 110 timing-controller audits passed. Total input was 9.05M
tokens versus 5.03M previously; 39 searches produced 130 capture records. Browser
queue p90/max reached 4m42s/6m27s. The known tab-pool issue remains separate.

A fresh six-window FRMI trial on `25e6804` answered in **6m14s**, exited 0 in
**10m17s**, and completed all **252 model requests and 253 tool jobs**. All 105
owned windows closed; receipt, handoff and timing audits passed. Astra opened
SEC/issuer evidence and asked concrete questions about disclosure timing, payment
conditions and customer identification. However, it accepted the initial November
11 gap without a broader sector investigation and declined to add the later
tenant-built/lower-capital construction explanation because it was not established
as a separate new catalyst. The prompt produced claim verification, but did not
reliably produce the intended challenge to coverage and interpretation. This is a
mixed single-run result, not proof of an answer-quality or cross-domain improvement.

The clean trial used `--browser-mode windows --browser-windows 6`. A preceding tab
attempt was stopped after a normal Moomoo URL rewrite caused cleanup to quarantine
the entire tab pool; later captures failed. Its 133 requests and shutdown receipts
are preserved separately. The live-site tab recovery issue remains unresolved;
the controlled native fixtures below did not cover this failure.

## Safari tabs and verified cleanup

The current CLI defaults to six page tabs in six reusable owned Safari windows. Background
navigation and DOM extraction overlap; each window serializes its visible capture.
`--browser-mode windows` retains the prior six-window path. The separate Tabs Helper
requires preparation and its own Safari Automation grant; the existing helper and
historical frozen runs remain compatible. See [implementation and limits](docs/safari-tabs.md).
All 330 offline tests passed. Real Safari checks retained full text, native images
and coverage across six pages, a cross-origin redirect and duplicate URLs. A
six-active/two-queued cancellation drained in 2.8s while preserving a separate
window; cancellation after the first real screenshot strip drained in 1.0s.
Wrong document leases and wrong selected tabs were rejected. The scripted-model
CLI completed with exit 0 and left Safari stopped; two cold-start/shutdown cycles
also passed. No paid model calls were used in these checks.

The six-page local fixture took 20.3s with six tabs/two windows versus 17.4s with
six independent windows. Tabs reduce window churn; this check does not establish
a speedup. Cold startup and final-window shutdown required native lifecycle fixes:
the helper launches without a default Start Page and, with the exclusive browser
lease, quits directly from the last verified idle owned window. Unrelated windows
and other browser clients prevent application shutdown.

Export the source-owned role prompts and runtime behavioral reminders without
inference using `PYTHONPATH=src:lib .venv/bin/python scripts/export_steering.py OUTPUT.txt`.
The export includes model effort settings, collaboration/delegation guidance, Terra
timing reviews, reader instructions and post-answer/compaction reminders, with source
locations. It excludes variable task evidence and the ordinary action schema catalog.

Current Astra/Sol guidance is general: answer the actual question with a supported
explanation, use judgment about useful detail, and share developing findings and
uncertainty. The targeted analytical lists and prescribed research strands have
been removed. Collaboration, evidence access, full-context forks and the mechanical
protocol cleanup remain. The historical trial below used the earlier, more detailed
guidance; it does not validate this wording.

The preceding window-mode revision defaulted to six task-owned Safari windows. Explicit tool
cancellation now reaches that job's browser operation and nested calls, drains
queued pages and waits for window cleanup. Accepted model calls and other services
keep their receipt behavior. Window creation and cleanup retain ownership across
cancellation; windows modified outside the task remain flagged for review.

This change passed 322 offline tests and actual owner/leaf request checks. A real
Safari fixture captured seven local pages in 30.1s with three windows and 26.2s
with six. The late targeted lookup took 20.6s versus 24.6s, so increased capacity
is not a uniform latency improvement. A nested tool cancellation closed six active
windows and discarded two queued pages in 2.2s while preserving a separate window.
All 21 fixture-owned windows closed. Those checks made no model calls and did not
replace the native helper; these are controlled local-page results.

A fresh FRMI run on `1b4979a` delivered its first answer in **11m37s** and an
addendum in **12m17s**, with 247 model requests and 4.58M input tokens. It exited
after **12m19s** with code 2 because one Terra request had an uncertain provider
504 failure; timing failed open and both user messages were delivered. All local
tools settled. The answer explicitly explained the lower construction-capital
burden, while the addendum clarified the non-binding LOI. It still missed the
specific November 11 AI/CoreWeave backdrop and omitted the earlier cash/capex and
year-end site-risk discussion. This improves observed delivery and token use, without
establishing equal explanatory coverage or a causal speedup from six windows alone.

The run used three full-context Sol forks and 25 search operations. Browser queue
p90/max were 3m03s/4m15s, versus 9m30s/11m26s in the failed restoration trial, which
also did more research. All 55 selected review views and 80 controller decisions
passed the receipt/input audits. Of 112 page windows, 111 closed automatically;
one error-page/redirect race triggered the ownership guard and was closed after
the run only after its exact requested URL and window identity were rechecked.
This remaining automatic-cleanup race is retained in the diagnostics. No model
recovery, additional allowance or semantic steering was used.

[Safari tab implementation](docs/safari-tabs.md) documents the current behavior,
validation, ownership limits and the earlier Inspector snapshot investigation.

The fresh FRMI trial on `2f69012` **did not deliver a user answer**. It exhausted
the unchanged 400-call allowance at 20m40s and exited 2 after 24m20s. All 400 purchased
requests completed; all tools settled, including two invalid-range file reads and
one cancellation. Total input was 11.59M tokens, versus 8.01M in the cleaned trial.
Sol used five full-context forks, adding a focused intraday investigation after
the initial event/background/challenge/drafting decomposition.

Intermediate collaboration recovered the missing cash-versus-capex scale, and
Astra developed the construction-responsibility comparison from an official deck.
The extra fork produced a checked intraday price/timestamp comparison. However,
the answer remained dependent on remaining receipt/chronology checks; the event
conclusion reached Sol just after the final allowed purchase, and Sol's next turn
was blocked. This is evidence of richer intermediate analysis, not validated final
answer quality or a completion improvement. The branch remains experimental.

Browser queues were also long: page wait p90 9m30s, maximum 11m26s, with one cancelled
search taking 10m to settle. The cleaned trial had similarly long queues but delivered
its answer before later work finished, so this is not evidence of a newly introduced
queue regression. All 72 selected review views, 713 native activity projections,
163 controller decisions and five full-context forks passed the receipt/input audits.
The published recording explicitly labels this run as having no answer; earlier
recordings remain available. No additional allowance or operator recovery was used.

This branch tests shorter owner/context instructions and action descriptions.
It removes repeated messaging, evidence-reuse and parking tutorials, duplicated
explain_self prose, and owner-facing scheduler/reader implementation details.
The native explain_self purpose/example and argument schemas remain unchanged,
along with delegation, verification ownership, preliminary review and full parent
context inheritance. Report versioning and evidence/image/header presentation
changes are outside this experiment. All 318 offline tests and lint/format checks
passed. Actual owner/leaf request construction verified unchanged action schemas,
the complete native explanation/example, full parent inputs and 1M configuration,
without model purchases.

The fresh FRMI trial on `0401933` answered in **14m35s**, versus **15m25s** in the
preceding run, and exited 0 after **21m46s**, versus **17m59s**. All 364 model
requests completed, with no uncertain receipts left. Total input fell from 8.94M
to 8.01M tokens, but more late research extended shutdown: 61 requests started
after the answer, versus 13 previously. Message preparations fell from 26 to two,
both delivered. The branch also contains the earlier final-header delivery fix,
so this is not a single-variable prompt ablation or a general speedup claim.

The answer retained the opening-day sector explanation and the main deal,
funding-status and deadline qualifications. It was less explicit about the lower
construction-capital burden and omitted the prior cash-versus-capex comparison;
related evidence arrived after the answer without a user addendum. All 71 selected
review views and four full-context forks passed the native-input audit. This is a
mixed clarity/performance result, retained on the experimental branch for review.
The historical results below describe their recorded source revisions.

Flat investigation forks are now the default for new runs. Persistent Astra/Sol
owners create leaf investigations; leaves surface substantial new questions to
their owner while continuing useful work. The action catalog and runtime enforce
this boundary. Recorded runs keep their frozen source and are not migrated by
this change.

In one exploratory FRMI pair, flat answered in 9m12s with 170 model requests,
versus 17m02s and 324 requests for recursive delegation. Worker assignments and
research paths differed, and the recursive case encountered a provider retry delay;
this is an observed workflow comparison, not a general speedup guarantee.

A fresh CLI implementation on `cli-v4.1-experimental`, from public main.
Filesystem inbox → persistent agent → filesystem outbound, with recipient Terra
preparing supplemental context alongside the agent.
The design and acceptance criteria are in [docs/design.md](docs/design.md).
The object map and filesystem tree are in [docs/layout.md](docs/layout.md).

Peer messages can select already-saved review evidence directly in the final-field
YAML header: `target: astra` with `review: [r123]`, or an entry
`{result_id: r123, section: passages}`. The existing standalone send tool reads this
header and delivers the exact body plus selected detail together; no explicit
preparation call is needed. The header cannot invoke tools or arbitrary file reads.
Explicit send_message preparation remains available for files, jobs and new tools.

Peer handoffs now show concise investigation updates: complete authored explanation
notes, direct research questions/actions, material outcomes and available reading
references. Routine plan/send rows, successful nested reader rows, full timestamps,
long operation IDs and browser capture metadata stay in the exact activity record.
Research questions are not clipped behind sorted argument metadata. Changed outcomes
do not repeat previously displayed arguments. Original histories and receipts remain
intact and retrievable.

Use `send_message(recipient, attachments={"review": ["r123"]})` alongside an addressed
final-field body to place a selected full saved reading in the recipient's context.
`{"result_id": "r123", "section": "passages"}` selects its passages, question,
finding and qualifications. Ordinary `references` retain compact previews. A summary
does not count as having seen the full reading; exact expanded views deduplicate
against the actual working input, including inherited fork context. Reopening via
`read_result` remains available. None of these presentation paths commissions Luna.

The first implementation passed 29 focused offline checks, including real send
workers, reference access, restart, compaction and full-context fork inheritance.
Re-rendering a retained FRMI input reduced the lead's timeline from 64,074 to 7,731
local text tokens and Astra's from 44,104 to 12,742, preserving the 34/27 exposed
reading sets. This is a presentation replay, not a measured live speedup or proof
of improved research coverage.

`edit_file` supports atomic exact replacements (`replacements: [{old, new}]`) for
small plan/file updates. Each old string must match once; an invalid later change
leaves the file untouched. Whole-file replacement still requires its observed
hash, and memory edits retain full-text owner approval. `notify=false` explicitly
keeps successful bookkeeping in the inbox without a separate owner/Terra turn;
failures still require attention. Normal notification is the default, avoiding an
implicit park for an actor that needs the result before continuing. Independent
research and ready messages can accompany these edits in the same response.
Native acknowledgements retain actionable job handles with compact framing.
Eighty-four focused offline tests passed across edits, tools, message continuations,
inbox control, real workers and expanded review evidence. The frozen-source live
findings are recorded below.

Sol leads investigation decomposition and can create new sibling investigations
as evidence develops; flat policy does not prohibit a persistent Sol from forking.
Astra retains complementary checks and substantive review. Before repeating an
owned question, agents use current plans/updates to route the follow-up and clarify
any changed ownership without a serial approval handshake.

The Sol lead is guided to use one reusable drafting leaf for substantial intermediate
review packages while it keeps coordinating research. The leaf inherits the complete
parent input, selects saved readings/passages for direct review, and can send its
draft to Astra with feedback returning to the persistent lead. Ordinary messages and
ready reports remain direct; no extra report acceptance state or automatic fork quota
is added. Preliminary review examines what was actually tested, whether evidence
matches the observation's scope/time/scale, and what a narrow unsuccessful search
leaves unexamined. This guidance contains no benchmark-specific answer hint.

The complete revised implementation passed 316 offline tests plus lint/format
checks. Fresh owner/leaf request construction verified the actual action catalogs,
1M context configuration, full parent-input inheritance and absence of the expected
benchmark answer in role guidance. These checks establish mechanics and shipped
inputs, not guaranteed agent behavior.

A fresh FRMI run on `3e47c73` answered in **15m25s**, versus **12m34s** in the
preceding Sol-led trial, and exited 0 after **17m59s**. All 319 model requests
completed. The answer recovered the missing opening-day sector context and developed
the lower construction-capital requirement; the expected explanation was not seeded.
Four Sol leaves included a drafting leaf reused for two packages. All 51 selected
message/reading views were present in recipient inputs; all four forks inherited
their complete parent inputs. Thirteen edits used exact replacements and sixteen
successful edits used quiet notification. One bad read range and one shell exit 127
were handled; there were no model failures, compactions or shell sleeps.

Astra's answer input fell from 101,503 to 66,725 provider-reported tokens, but total
request input rose from 5.52M to 8.94M across more research and Sol turns. These
totals include reused input and are not a billing estimate. The recording contains
100 captures and 98 reader calls, versus 77 and 72 previously. This single trial
supports better coverage of the identified gaps, not a general quality or speedup
claim. Full receipt, evidence, controller and activity audits passed; the published
graph preserves the complete run and post-answer work.

That run also exposed 26 preparations whose final message bodies arrived in later
turns; all were eventually sent. The subsequent final-header review path passed
318 offline tests and a separate native Sol delivery check: one completed request,
10.7 seconds, no explicit preparation call or draft, with the selected saved evidence
expanded for Astra. This bounded check is separate from the FRMI recording; the
recorded E2E did not use the later delivery change.

The common loop, native provider adapter, durable messages and isolated tool
runner are implemented. Persistent Astra/Sol identities share the same loop;
Terra gathers context without taking over their work. Tools are ordinary Python
files in each agent's `tools/` directory, with native definitions discovered from
typed entry points. New messages and actual results wake agents; waiting and
routine send acknowledgements spend no inference.

Completed tool results enter the owner's inbox immediately; the timing review below
does not commission another research pass. Direct user messages can commission
supplemental Terra context. Peer reports and delegated assignments retain their
exact bodies for the recipient. An owner
can request specific context by addressing a message to its Terra. Unread instructions join available results in the
next turn. Routine Terra notes are staged without buying an owner turn; useful
additions can arrive later. Preparations accepted by older runners retain their
recorded handoff semantics during recovery.

Terra receives durable activity facts and retrievable original call records.
Routine activity and plan edits never trigger inference by count or age. Ordinary
tool failures return directly to the owner; uncertain effects can wake monitoring.
A requested context pass can absorb up to eight recent routine packets for the
same work scope; older originals remain in the journal and inbox files. Instruction
packets retain sender/recipient and the actor's recorded assignment separately
from root-request provenance. Direct requests to Terra reply to their requester.
A non-watching runner may exit with only routine activity left. Required context and tool
continuations take precedence. Its working view keeps at most eight prior notes
of 512 tokens each, plus an older approved memo if present and the current
request's exact native history. That prefix stays frozen across asynchronous
tools. Full packets and responses remain in the audit history. Attachments are
references in Terra's input; their original owner-facing package is preserved.


An owner or fork's inbox is durable immediately; starting its next model turn is a
separate decision. While the owner is busy, new inputs accumulate. Once it is idle,
its own Terra receives one compact snapshot of eligible updates, result previews,
its latest explanation/plan and owned pending jobs. This timing pass advertises no
tools and does no research. It returns final-field YAML with `disposition: deliver`
or `stage`; a short reason stays in the exact native history and scheduling
receipt rather than generating an extra peer message.

- `deliver` permits the next owner turn with all pending inputs.
- `stage` retains updates for the next otherwise-justified turn, across restart;
  a queue containing only staged background can remain parked.

Terra decides only whether the inputs justify a response now. It cannot schedule
a pause, wait on named jobs or create a future wake deadline. Staging creates no
timer: new arrivals can prompt another decision, and retained background joins the
next useful turn. Already-recorded holds from older runners retain their original
recovery behavior; new hold/deadline requests are invalid and fail open.

Direct user and urgent input, missing-final-message repairs, and Terra's explicit
context notes bypass this review. They can bring staged updates into the same turn. New ordinary input
can trigger reconsideration; unchanged waits do not buy model turns. A timing
review that is empty, invalid, failed or exceeds 30 seconds falls back to delivery.
A late decision cannot suppress already-consumed inputs. An accepted model request
may still finish in the background after its scheduling deadline; it is not
blindly cancelled/replayed. Failed purchases remain visible for operator recovery.
Native histories, original bodies and receipt identities remain unchanged.

`send_message` still independently waits for attachments the sender selected.
Explicitly requested Terra context gathering still has its normal tools. Its
`disposition: stage` note is distinct from the inbox controller staging original
updates. Fork reports use ordinary messages; no fork-completion contract or report
approval gate is introduced.

The two-choice controller and missing-body repair passed 54 focused offline tests,
including real asynchronous tool workers, draft delivery across restart, retained
background joining a later result, independent fork controllers and historical
hold recovery. The scripted repair scenario delivers the exact final body and
frozen attachments without a Terra timing purchase. No fresh live benchmark or
latency/answer-quality improvement is claimed for these changes.

The earlier three-choice controller (`3302b9a`) passed 265 offline tests and macOS/Linux
CI, including real asynchronous tools, independent fork controllers, restart,
urgent bypass, stale decisions and deadline/failure release. Three scoped live
Terra6.1/medium checks chose the expected deliver/hold/stage decisions in
3.23s/2.83s/3.07s; all three purchases settled, with no owner model, tool execution
or browser calls. These are controlled response checks.

A fresh FRMI run on `3074687` exercised all four owner/fork Terra scopes. Its
52 timing reviews chose 45 deliveries, five holds and two stages, with no
fallbacks or scope/dependency audit violations. Review latency was 3.07 seconds
at the median and 9.71 seconds at maximum; the largest review input was 7,276
estimated tokens. One hold expired after 30 seconds, three released on their
named dependencies, and a later delivery superseded the remaining hold.

The first execution exited 2 after 7m49s without an answer: one Sol fork received
`server_is_overloaded` and `Retry-After: 309` before any output or tool dispatch.
The adapter did not retry. After receipt inspection and explicit recovery, the
same frozen workspace answered in a further 4m52s and exited 0. Across both
phases, 146 requests have terminal receipts: 145 completed and the retained
overload failure. The recovery used 16 new requests within the original allowance.
Elapsed time to answer was 20m46s, including an 8m05s operator gap; this does not
establish uninterrupted latency or a causal speed comparison. The activity
export preserves that gap and the failed purchase.

The run had no compactions, explanation repairs, shell sleeps or failed tool
receipts. One shell invocation returned 127 because `python` was unavailable.
All 16 authored peer packages passed incremental-activity/source-grant checks,
with no duplicate activity revisions in actual model inputs. The final-field
answer was retained exactly. These checks establish receipt and delivery
behavior, not independent validation of every research claim.

A fresh repeat on the same frozen runtime delivered an answer in **14m01s**
without operator recovery. A nested Sol fork again received `server_is_overloaded`,
this time with `Retry-After: 352`, and remained blocked. The other agents completed
the answer; the CLI exited 2 after 14m03s because of that blocked fork. All 207
requests settled: 206 completed and one failed. Four forks were created, including
an Astra verification fork. The 75 timing reviews had a median of 5.21 seconds
and a maximum of 14.67 seconds, with no fallback or mechanical audit violation.
The final Sol handoff was present in Astra's answer input; all 23 authored peer
packages passed activity/grant checks. This reproduces the missing-retry problem
while showing that the main answer can finish without the failed nested report;
it is not an error-free latency sample.

Owner/fork guidance now makes verification responsibility explicit: each agent
verifies its own contributions, and parents normally reuse supported findings
within their stated scope. Leads reconcile and integrate; Astra judges coverage
and the final explanation. New inferences and concrete gaps/conflicts still need
checking. Forwarding does not require every parent to reopen the same evidence;
handoffs should include the support and limitations needed to use their findings.
This changes instructions, not message acceptance or the timing controller.
Eleven focused offline checks passed, along with actual request-construction
checks for Astra, Sol and their forks. All 56 owner/fork requests in a fresh run
on `e13784c` received the updated guidance.

That run answered in **10m42s**, compared with 14m01s in the preceding trial.
Astra made no explicit source-opening calls (11 previously); the lead made eight,
mostly for its own economics investigation, including one initial scope check of
received price context. The observed reuse matches the guidance, but source
selection, coverage and provider conditions differ; this is not a controlled
speedup or an answer-quality guarantee.

All 186 model requests have terminal receipts: 181 completed and five failed.
Four Luna requests received explicit overload errors. A separate small reader
request emitted 195,798 characters, including a repeated 79-character fragment,
before reaching the 900-second deadline. Its incomplete response was not accepted
as a reading. The answer arrived before that timeout; the CLI exited 0 after
20m47s, with the optional extraction's tool receipt still uncertain. No operator
recovery or in-run source changes occurred. Model retry/output bounding and that
uncertain tool receipt remain separate reliability issues.

The current reader path now bounds Luna output at 8,192 tokens, 65,536 text
characters and 4 MiB of stream events. The token limit is sent on the OpenAI route;
the Codex route keeps its existing request format and enforces local text/token
bounds. Sustained exact repetition across 4,096 characters stops earlier. Native
images and medium effort are retained. Partial text and stream chunks are saved
at most once per five seconds while events arrive, and at termination; they are
diagnostics, never accepted evidence.

At five minutes, the reader's existing owner/fork Terra receives one bounded
snapshot through its ordinary scheduler, with no research tools. It may cancel,
request a retry or continue within a seven-minute per-attempt ceiling. Invalid,
unavailable or stale decisions cannot extend the read. All attempts and backoff
share a fourteen-minute ceiling, shortened to leave ten seconds before the outer
tool deadline so the worker can record its result. Controller decisions wait at
most thirty seconds, and only one review is allowed per logical read.

Ordinary owner/reader/compaction calls may make one new purchase after an explicit
overload, honoring Retry-After hints up to ten minutes and the remaining reader
deadline (two seconds without a hint). Deliberately stopped stateless readers may
make one repair attempt with the same source/images and a more concise instruction.
The prior local stream must have exited first. Its failure receipt and any remote
billing/completion uncertainty remain visible; closing a connection is not a
provider cancellation acknowledgement. Unknown disconnects, timeouts, crashes and
failed Terra decisions are not automatically replayed. Each attempt consumes a
separate allowance and receipt; successful retries remain reusable after restart.
No global model slot limit is introduced.

Astra/Sol guidance also separates factual reuse from independent judgment of
importance. Leads inspect saved passages for decisive conditions or mechanisms
missing from compact findings; zero reads is not an objective. Substantial causal
plans assign event/mechanism research, surrounding context and an independent
challenge of what the current explanation leaves unresolved. Useful independent
questions run together without a fixed fork count or renewed parent certification.
This guidance is not proof of improved answer coverage; that requires another live
task comparison.

Sol is encouraged to share developing evidence, tentative interpretations and
questions with Astra early enough for feedback to shape the investigation. Astra
engages with those ideas while Sol continues independent work. Ordinary final-field
messages, selected evidence and automatic activity deltas carry the exchange;
there is no fixed check-in quota, acknowledgement loop or approval gate. This
replaces the reverted directive for a separate personal analysis beyond each
handoff; quality is assessed through useful exchanges and the resulting answer.
Sol now foregrounds consequential details and explains why they matter, including
conditions, comparison bases, timing, counterevidence and unresolved implications.
Astra engages with that material while work continues and retains supported nuance
in the answer even when the headline is unchanged. Selected citations/passages
provide the context; default reading previews stay compact. This adds no required
message template, acknowledgement turn, attachment expansion or reader call.
When useful findings are already available, Sol sends the developing account in
the same response that launches follow-up research. Unfinished checks are stated
in that message; research calls do not require postponing it.

Flat adoption validation: 299 offline tests plus lint/format checks passed. The
legacy recursive-path fixture explicitly selects its historical policy; the new
default still rejects leaf creation. Owner and leaf native-request checks confirm
the updated profiles, capability catalogs and 1M context configuration.

Three bounded retained-input continuations exercised the collaboration guidance.
The first Sol attempt requested another extraction without sending an update;
that research request was recorded and not executed. After making same-response
reporting explicit, Sol immediately returned a substantive intermediate message
with selected evidence, quantitative context, conditions and pending checks.
Astra's separate continuation retained additional capital-scale and deadline
detail, but still omitted another contextual point. All three model purchases
completed; original evidence and native inputs were preserved, with only role
prose changed. These are limited behavioral observations: no fresh full FRMI run,
live back-and-forth, simultaneous message-plus-call response or general quality
and speed improvement was established.

A subsequent fresh FRMI run on `895457e` delivered its initial answer in **10m40s**
and a substantive land-lease-risk addendum at **13m04s**, then exited 0 at **13m05s**.
All **222 model requests completed**, versus 170 in the prior flat run's 9m12s
answer. Two Astra leaf forks covered sector context and causal alternatives; Sol
owned company economics. Intermediate exchanges included Astra reopening saved
evidence, correcting debt terminology and refining the capital-burden explanation.
Sol's full synthesis reached Astra before its first answer. However, the land-lease
condition was already in that input and was omitted until the addendum: richer
collaboration did not eliminate selection errors. All activity/access/controller
audits passed; two file reads failed on invalid ranges and one shell command could
not find `python`. No model failures, compactions, shell sleeps or operator recovery
occurred. This is one observed tradeoff in speed, cost and detail, not a controlled
quality improvement. The recording preserves both answer deliveries and the tail.

Earlier reader-safeguard validation: 293 offline tests passed, including real SSE
failure streams, retry/approval recovery, controller decisions and nested worker
deadlines. All 164 successful retained Luna streams passed the new guards; replay
of the observed runaway stopped at 5,414 characters, versus 195,798 originally.
That is a guard replay, not a measured wall-time speedup. A small live check on
committed source returned valid extraction JSON/ranges with the original native
screenshot in 10.74 seconds; Terra cancelled an explicitly hypothetical obsolete
reader in 2.24 seconds. Both purchases completed. No fresh FRMI answer or live
overload/runaway was exercised. The source distribution and wheel also build offline.

A subsequent fresh FRMI trial on `dc6db33` exercised intermediate collaboration.
Sol requested Astra's existing price work; Astra supplied it and emphasized the
need to explain the opening session separately from the later announcement.
After reviewing Sol's developing economics evidence, Astra corrected a debt
definition and Sol explicitly adopted the correction while research continued.
The actual answer input contained Sol's substantive readiness update. Its polished
report arrived later, adding an original FT headline/publication-metadata citation;
the FT body remained paywalled. The answer included both the AI-sector backdrop
and the customer-built data centers' lower capital requirements.

The answer arrived in **13m29s**, versus **10m42s** in the preceding full trial and
**8m26s** in the earlier comparison. Natural CLI exit was **15m37s**, with all
**276 model requests completed**: Astra 12, Sol 68, Luna 93 and Terra 103. The run
created two Sol forks and captured 98 pages; three failed file reads and three
nonzero shell results were recovered. All 23 peer packages passed activity/access
audits, with no duplicated activity in native inputs. This is useful evidence of
discussion and restored coverage in one trial, not a controlled speedup or general
answer-quality guarantee. Reader safeguards also changed since the preceding run.

An earlier attempt was separately interrupted by exhausted local storage before
an answer. Its 106 purchases and uncertain effects were retained and reconciled
without replay; no evidence from that workspace was imported into the successful
repeat. The original 400-call total allowance covered both attempts. The profiler
now links reader progress and skipped-retry receipts to their actual purchases,
and retains unstarted retry intents without inventing model calls. Twelve focused
profiler tests and the complete successful-trial export passed.

Plain addressed final text is sent automatically, including cited published
source IDs; it needs no `send_message` call or receipt acknowledgement.
The model-facing `send_message(recipient, attachments=None)` accepts selected
files, references, results or tool preparation. It takes the exact final-field text, freezes selected file revisions,
waits on named existing jobs or new contextual tools, and publishes one complete
package. Prepared attachments survive until the next addressed final response;
no second send call is needed. A missing final body still produces an explicit
recovery result that directly wakes the sender without a Terra timing gate. The
notification states that nothing was sent and requests the addressed final-field
message. Compact previews retain tool status and required instructions, including
when a separate summary is present. Bodyless sends retain their destination as a pending draft, even without attachments. Frozen
old tool versions remain executable; complete final messages are never rejected
merely for omitting an unnecessary preparation payload. Terra's explicit final
target also overrides the default requester, without forwarding that requester's
original inbox inputs. Delivery does not end the agent's assignment. Only continuous Astra can
create persistent Sols. Self-forks pin the exact parent request and retain the
owner's identity, with separate history and writable files.
Each fork also has its own `terra-<branch ID>` context identity. Its read grants
cover that fork and its inherited parent sources; sibling-private files are not
implicitly granted. The lead retains its separate `terra-<owner ID>`.

Plain file attachments and tool results are delivered without model calls. To
prepare new evidence, explicitly list `extract` (with its actual question) in
`attachments.tools`, or attach a previously prepared result. Published
`source:<sha256>` references identify exact immutable bytes; citing one in final
text forwards it and its declared supporting sources. Recipients get read-only
local copies without access to the sender's private directories. Final-field text
is preserved unchanged. Owners can read their own fork outputs.

New model-facing evidence metadata uses stable workspace-wide `s123` source and
`r456` completed-reading handles. Their immutable journal registrations survive
reindexing and handoffs; tools resolve them only through the actor's existing
source grants. Full hashes remain internal and old `source:<sha256>` references
still work. Original files, quotes, native histories and canonical SearchResult
JSON are unchanged. Standalone `r456`/`s123` mentions, prefixed references and
`[title](r456)` links all forward through the sender's existing grants; paths,
URLs and arbitrary bare hashes are not treated as handles. Cite
`[title](source:r456)` in final text. CLI/inbox display
and derived `message.view.md`/`citations.json` resolve available reading URLs;
`message.txt` and the recorded final body remain exact.

`read_file` returns exact text pages with explicit continuation coordinates; it
never replaces the requested range with an LLM summary. Generic result delivery
and large shell output likewise perform no inference. Large results retain their
full bytes and source references; a tool-provided summary may accompany them.

Completed readings now default to a compact finding: result/source IDs, available
title/publication date, the saved summary and qualifications, and an image-relevance
flag. Exact passages, summaries of surrounding sections, visual explanations,
capture inventories and reader provenance remain in the immutable reading. Use
`read_result(result_id)` or its paginated sections to inspect them without inference;
`read_file` still returns the requested original bytes/pages. Explicit retrieval
results bypass the automatic compact projection. Native images selected by search
still accompany its result, and Luna still receives the original native images.

The same display applies to selected/cited reading files and complete readings
embedded in ordinary tool results. A nested view is recognized by reconstructing
and verifying its canonical ID; projection never opens an arbitrary referenced
object. Ordinary user JSON and saved tool outputs remain exact. Short views are
deduplicated only while present in the current working context.

Luna's existing read is instructed to make the summary and qualifications
self-contained, normally around 100–250 tokens combined, retaining decisive dates,
amounts, units, conditions and uncertainty. This adds no separate summarizer or
model request. Display keeps complete existing summaries/qualifications rather
than enforcing that token target mechanically. If their displayed object exceeds
4,000 characters, a visible retrieval notice replaces the whole finding; it never
shows a claim with a clipped condition or records the omitted finding as viewed.
Sol selects readings supporting the current report; the timeline retains the full
investigation without forwarding its entire source list into every message.

This compact-evidence checkpoint passes 224 offline tests. A read-only replay of
73 retained FRMI readings reduces their preview text from 94,569 to 18,441 estimated
tokens, with a median of 239 and maximum of 828. Every existing summary and
qualification is retained; none of these readings needed the oversized-view notice.
On the same recorded report sequence, the final handoff drops from 11,808 to 9,139
estimated tokens, after the earlier dependency/deduplication fixes. This comparison
uses existing Luna output, without new model calls. It measures presentation size;
live compliance with the new summary guidance, answer quality and elapsed-time gains
remain to be tested in a fresh run.

New identities use `explain_self` to record what they observed, why they chose the
upcoming calls, and enough context for another agent to understand their goal and
continue the work. The explanation has no required headings or length limit.
`tools_calling` contains executable tool names and argument objects:

```python
explain_self(
    explanation="The two inputs describe different dates; inspect both originals before comparing their claims.",
    tools_calling=[
        {"name": "read_file", "arguments": {"path": "work/source.txt"}},
        {"name": "read_file", "arguments": {"path": "work/notes.txt"}},
    ],
)
```

That single native call launches the entries through the ordinary job scheduler.
For executable batch schemas, explain_self is the only advertised native function.
The request's action catalog contains the current per-agent tool descriptions and
argument schemas; the full frozen definitions remain available to dispatch.
Forks rebuild their own catalog with their actual permissions. Historical note-only
schemas retain their old native interface, and recorded requests remain unchanged.
Each uses the frozen tool definition and the actor's usual permissions, source
grants, result delivery and cancellation. A finished read can reach the actor
while another entry is still running. Calls that depend on a result belong in a
later turn. Do not also emit the listed calls separately; mixed forms are rejected
before effects to avoid duplicate execution. `functions.`-qualified names are
accepted, but prose is never interpreted as an executable request.

The harness persists the explanation and exact action payload before submitting
jobs. The native response remains intact; the one native acknowledgement lists
entry job handles. Derived actions have explicit batch links rather than fabricated
native calls or outputs. Interrupted dispatch resumes idempotently from the recorded
response and frozen sources. Memory approval recognizes the owner's exact declared
edit, while identity and memory ownership rules remain the same.

An empty response parks. An explanation with `tools_calling=[]` and `wait=true`
leaves a waiting note without buying an acknowledgement turn. Final-field text
remains the outgoing message; a listed send_message performs its usual attachment
preparation before delivery. Empty-batch notes can still accompany separate native
calls for compatibility. Old frozen explanation schemas, including informational
name lists, retain their original semantics; they are not reinterpreted as effects.

Every authored peer message automatically includes a frozen activity delta for its
sender, recipient and assignment. Progress, questions, blockers and conclusions use
one path; `kind: report` is no longer required. The exact final-field body remains
separate. The delta shows recorded explanations, every actual tool attempt and key
arguments, current outcomes and saved-result references. A late outcome updates the
original operation even when its turn was already sent. Long explanations/arguments
remain complete in the attached JSON; its compact preview labels any excerpts.
Only explicitly selected/cited evidence is expanded. Other saved readings are
available through granted references, without automatically inlining their results.

Delivery knowledge derives from successful message receipts, never preparation or
a model's acknowledgement. Retry/restart reuses the frozen package. Concurrent
packages may overlap; stable operation IDs/revisions suppress repeated or stale
entries against the recipient's actual working context. Child messages retain
original IDs when forwarded. Previous-delta links preserve retrieval across
compaction and out-of-order delivery without recursively reattaching prior bundles.
A cursor means delivered, not understood. These paths commission no summarizer or
ordinary-operation monitoring turn.

Transitive evidence grants do not imply inline previews. Selected reading previews
are deduplicated only while present in the working context, with exposure receipts
carried through native turns and fork seeds. Compaction clears discarded previews;
explicit read_result/read_file retrieval remains complete. Private memory/native
model inputs stay private, and no message declares an identity finished. Astra
reviews coverage, contradictions and material pending work against the original
question rather than delegating the sufficiency decision to Sol.

Astra marks an actual user answer with `kind: answer` in its final-field header.
After verified delivery, later inputs for that same task use a frozen working view
of the exact owner directions, delivered answer and subsequent native tool history.
The full audit history and source grants stay intact, and late findings can produce
corrections. Progress messages and undelivered answers do not select this view;
new user directions or another task use the normal context. This selection needs
no model-generated compaction and does not close identities or cancel jobs.
Substantial growth of the continuation returns it to normal pressure handling;
a newer owner-approved compaction supersedes the older selected view.
Sol and Astra are instructed to deliver ready reports/answers before optional plan
cleanup and memory/index maintenance. Independent cleanup can share the response.
Memory edits still require exact owner approval. These prompts guide priorities;
there is no semantic report-completion gate.

Research guidance distinguishes redundant corroboration from missing material
analysis: mechanisms, scale, timing, competing explanations and consequential
conditions. Explicit readers receive the original task context alongside the focused
question, and retain it in reading provenance. These changes make decisions and
coverage inspectable; they do not by themselves establish better answer quality.

This checkpoint passes 205 offline tests and macOS/Linux CI. In three fresh live
first-response checks (two Sol6.1 and one Astra), one explain_self call executed
two exact file reads without a repair turn. Each check took 4.7–4.9 seconds.
Sol then used the returned contents to deliver a report with its explanation and
two-operation timeline. All four model requests and ten tool jobs settled cleanly,
with zero protocol repairs. These are bounded file and handoff checks, not a new
FRMI/AVGO quality benchmark. The earlier informational name list produced no read
calls in three first-response samples; executable entries remove that separate
call-generation step.

A fresh FRMI e2e on `c975489` then completed naturally with the same question,
models, 400-call ceiling and three Safari windows as the preceding run:

| Measure | Previous FRMI | Executable explanations |
|---|---:|---:|
| CLI launch to answer | 7m48s | 10m00s |
| Natural CLI exit | 9m40s | 14m40s |
| Model requests | 113 | 177 |
| Luna requests | 38 | 79 |
| Capture records | 44 | 80 |
| Reported input tokens | 4.81M | 10.58M |

All 177 model requests completed, with no unsettled purchases or operator repairs.
The run recorded 48 executable explanations, 88 batch-entry jobs and 18 report
trails. Five requests omitted the required explanation and were repaired through
normal input; three source-access errors arose when Terra named reading IDs but
forwarded only screenshots, then recovered after Astra requested the readings.
Both forks launched together. No shell sleeps occurred; Sol compacted twice.
Luna's longest request was 23.0s, but the broader workload produced a 202.5s maximum
browser-page queue. Astra's largest text-input estimate reached 423,035 tokens.
The final lead report forwarded 74 reading attachments, 73 already received by
Astra; repeated reading previews remain an identifiable context-cost issue.

The subsequent handoff/context fixes pass 218 offline tests, including large report
trees, original-byte access, repeated transfers, compaction, partial readings,
short-handle forwarding, cross-identity denial and late corrections. A read-only
projection of the 18 retained FRMI reports reduces inserted text from 754,874 to
148,623 estimated tokens; the final lead report falls from 116,761 to 11,808.
Message bodies and source grants are preserved. This reuses the recorded consumption
order and compaction boundaries; it is not a fresh model run or an end-to-end speed
measurement. The recorded FRMI times above precede these fixes.

The answer added financing scale, the customer-build structure, primary 10-Q
conditions/capex, attributed Amazon identification, and a QQQ comparison. Selected
quotes in cited readings matched captured originals and all final citations had
recipient grants. Precise intraday attribution to the late-Friday FT timestamp
remains a qualification in the specialist report. The 4m40s post-answer tail was
mostly Sol's compaction/final synthesis and Astra's context saving. This is one
observed run, not a controlled quality score or causal speed comparison.

A fresh FRMI run on `4090041` exercised generic peer messages and incremental
activity after the compact-evidence fixes, with the same question, models/efforts,
400-call ceiling and three Safari windows:

| Measure | Prior executable-explanation run | Incremental messages |
|---|---:|---:|
| CLI launch to answer | 10m00s | 8m26s |
| Natural CLI exit | 14m40s | 8m36s |
| Model requests | 177 | 134 |
| Reported input tokens | 10.58M | 4.98M |
| Compactions | 2 | 0 |

All 134 purchases settled, without manual steering, model failures, protocol
repairs or shell sleeps. Both forks launched in one batch. All 25 authored peer
packages included activity; the receipt/native-input audit found no missing deltas
or repeated activity versions. It recorded 51 late status updates. Astra's actual
answer request contained the final Sol primary-source update. The answer included
the customer-build capital model, liquidity scale, conditional lease status and
the distinction between deferred principal and new financing. This does not
establish complete research coverage or a causal speedup from the delta alone.

Three file reads/extractions failed because a fork wrote under `work/scratch/`
through bash, then requested `scratch/` through file tools; it recovered using
the correct paths. The largest combined peer input was still about 22k tokens,
including a 15.7k-token activity preview. Every operation remains visible, so
large batches can exceed the preview's soft detail budget. Browser page queue
wait peaked at 96s. These remain useful follow-up targets.

The runtime passed 233 offline tests. A subsequent display-only correction
(`d5f1fa9`) maps the new activity reference fields to short handles; 15 focused
checks and macOS/Linux CI passed. Replaying the 25 frozen previews reduced their
aggregate size from 119,911 to 108,285 estimated tokens while preserving all
operations and explanation text. That correction was not present in the timed
run, and this replay made no model calls.

For substantial work, owner instructions call for `work/plan.md`: numbered tasks,
dependencies, owners, status, expected evidence and stopping conditions. Launch
all ready independent forks together, do useful lead work, and integrate their
returns. Child forks can decompose their own bounded subwork. The plan is a plain
editable file, with no validation or submission gate.

Each identity and fork has private `work/` and `scratch/` directories. File tools
accept `scratch/...` or `~/scratch/...`; shell commands use `$BLOOM_SCRATCH`.
The host HOME is unchanged. New forks expose `memory/` as a read-only view of the
owner's Markdown files; legacy branch directories are preserved, and their SDK
memory reads resolve to the owner. Canonical attachment paths survive forks and
monitoring. Older relative inbox references resolve only through existing read
grants; ambiguous references require an absolute path.
Existing frozen instructions and tool versions are preserved. Updated planning
and parking guidance is seeded into fresh identities; old workspaces require a
deliberate instruction/tool update before adopting that guidance.

```sh
uv sync --group dev
.venv/bin/bloom41 --root logs/demo-first demo
```

The demo uses explicitly scripted models, real sandboxed shell/file execution and
real message delivery. It checks the returned arithmetic evidence and verifies
that idling buys no new decisions. Use a fresh root; scripted workspaces cannot
subsequently be used for live inference.

For real use, create a separate workspace. Ordinary execution needs no request grant:

```sh
.venv/bin/bloom41 --root workspace-runs/first init
.venv/bin/bloom41 --root workspace-runs/first post 'Your task here'
.venv/bin/bloom41 --root workspace-runs/first run
.venv/bin/bloom41 --root workspace-runs/first status
```

The default provider uses an existing Codex login; `--provider openai` uses
`OPENAI_API_KEY`. Credentials never enter tool environments. Installation and
initialization start no inference. Purchases retain usage and durable receipts,
without a production request quota. For an operator-controlled evaluation, use
`evaluate --calls 20` instead of `run`. Its separate controller counts every
physical purchase, including nested readers and retries. It drains accepted
purchases and exits 3 if another purchase would exceed the test ceiling; no
remaining-count or exhaustion instruction is sent to an agent. This means the
evaluation paused with unfinished work, not that the inquiry completed. See
[evaluation control](docs/evaluation.md) for recovery boundaries.
All profiles retain a configured 1M capacity; the
local admission check counts text and reserves output space, not exact image cost.
Provider requests have a 180-second network inactivity timeout and a separate
900-second overall deadline. Active streaming can exceed the idle timeout. The
CLI exposes these as `--idle-timeout` and `--request-deadline`; timeouts retain the
partial stream and an uncertain terminal receipt instead of retrying a purchase.
There is currently no automatic model-request retry/backoff loop, including for
HTTP rate limits and explicit transient SSE overload errors. A `Retry-After`
included in an SSE overload error is retained in its trace but is not acted on.
Explicit overload before output can therefore block an owner until inspected
recovery; this is a known reliability gap, separate from protecting uncertain
external tool effects.

`chat` accepts input continuously; `/urgent`, `/status` and `/quit` are available.
`run --watch` waits for new input. `inbox`, `usage`, `tools` and `reindex` inspect
the durable workspace. After inspecting a failure, `resume ACTOR --reason TEXT`
explicitly permits recovery: completed responses are reused, and failed purchases
remain recorded rather than silently retried. Budget-blocked requests that have
not started resume automatically after an allowance is added.

Files, native requests/responses and event receipts are authoritative; SQLite is
a rebuildable index. Prepared effects are checked again before execution when
new user input arrives. Accepted but unsettled effects remain uncertain after
restart. Runtime data, credentials, transcripts and private notes are excluded
from Git and packages. V3/v4 workspaces are not migrated.

On macOS, workers use an explicit filesystem sandbox plus actor-bound loopback
API credentials. Cross-agent/control-file denial is tested with real subprocesses.
Elsewhere, arbitrary scripts require explicit `--trusted-tools`; there is no
claim of OS isolation in that mode. This is tested filesystem/API isolation,
not comprehensive protection against every OS exploit.

Safari search is connected through a scoped browser service. `search.py` discovers
at most five candidates by default; `max_sources=1..20` chooses a ceiling, not a
minimum quota. A shorter result is valid, and explicit URL lists are processed as
supplied. It starts the explicit reader as each usable source becomes
available, including its native images. Reading overlaps the remaining parallel
Safari captures. Captured sources immediately enter the owner's inbox as unread
references without waking an idle identity. Distinct useful reads arrive as they
finish while other sources/readers continue; the final ranking does not hold them
back. Pending updates are consumed together on the identity's next turn. Identical
evidence is not republished; a sole/final read uses normal completion delivery.
Search then returns up to seven relevant distinct sources and
at most two visual sources inline. Nested sender preparation retains its complete
package semantics and does not wake its owner on each partial result. Saved originals and
capture failures remain available. The separate **Bloom v4.1 Browser Helper** does
not replace v3's helper.

Native capture state is isolated by task-owned window ID and directory. Separate
windows can load, scroll and take native screenshots concurrently; operations on
one window remain serial. The shared native lease honors older exclusive clients,
and cold image-helper compilation is serialized. A two-window real Safari fixture
check retained correct text and all four screenshot strips for each page (19.8s
serial, 11.5s concurrent). This is a capture check, not a full research benchmark.

Each CLI browser service admits six page slots by default. Tab mode uses
`--browser-tabs` for loading capacity and `--browser-windows` for capture windows
(defaults six and six); legacy window mode uses six independent windows and expects
Safari to be running. Admission is per page, including discovery pages, rather
than per search batch. Searches take turns within each priority class; direct URL
reads get preference, and every fourth admission serves the oldest waiting page.
Joining a source already queued by the same owner promotes that capture instead
of duplicating it. Completed sources stream immediately and the final result keeps
discovery rank. Page queue, admission, window-open and completion events make queue
time distinguishable from capture time. Cancelling the service coroutine drains its
page tasks and releases admission; uncertain accepted navigation is never blindly replayed.
Explicit tool-worker cancellation also reaches its accepted browser operations,
including nested tools. Controlled browser cancellation records a terminal result
after cleanup; unknown transport failures retain uncertainty and are not replayed.
The historical runs below predate this cancellation propagation.
The window setting bounds one CLI service, not multiple independently launched CLIs.
Both native helpers serialize short Apple Event commands. The legacy helper stays
unchanged; the Tabs Helper adds fixed-slot leases and cold-start/shutdown handling.
Network loading and window-specific screenshot work overlap around those commands.

A controlled real Safari comparison used six fresh delayed pages plus a late
targeted URL, with full text and native 512×1024 screenshots. The former batch
service took 52.0s overall and 51.0s for the targeted lookup; three-window page
admission took 31.7s overall and 22.5s for the lookup (1.64×/2.26× respectively).
All 14 captures passed text/image/coverage checks, three concurrent page loads
were observed, and every test-owned window closed. Concurrent screenshots were
visually checked for source identity and scroll order. That checkpoint passed
137 offline tests. These fixture results exclude model calls and capture reuse;
the later combined FRMI run on `be03faa` is reported below.

The browser shares successful URL/geometry snapshots within one owner and its
forks for five minutes, including a matching capture already in flight. Original
capture times and reuse provenance remain explicit; reuse does not extend the
snapshot's age. `search(..., refresh=True)` requests a new navigation. Private
snapshots are not shared across unrelated owners. Different questions can reuse
capture bytes while receiving separate reader evaluations. Identical source,
images, question and meaningful context reuse a completed reader receipt.
For direct URLs, supply the actual `question`; `query` can be omitted or empty.
Only discovery needs a nonempty query. A URL read without a question or query is
rejected before capture instead of commissioning a context-free reader.

`extract(path, question, ...)` reads the requested source/range in independent
32k-token windows at Luna's medium effort. It returns host-validated verbatim
excerpts and ordered summaries of omitted text above, between and below them.
Uncovered ranges and failed windows are explicit; the reader never substitutes a
summary for an exact file read. Native images accompany the first text window,
with that comparison scope recorded. Identical completed reader requests within
one owner (including its forks) reuse their original receipt; independent sources
remain concurrent. An uncertain accepted purchase is never automatically repeated.
Search results and message forwarding do not commission another generic reader.
Each completed extraction is a versioned, immutable `SearchResult` in the existing
object store. `result_id` names its saved question, exact passages, omitted-text
summaries, native image IDs, coverage, limitations, capture context and reader
provenance. `source_id` still names the original document bytes. Both use the
existing `source:<sha256>` namespace and explicit recipient grants.

Forward `result_id` in the final field or through `send_message`'s
`attachments.references`/`results`. Its declared source/image dependencies
travel with it. The recipient automatically sees a compact view of the existing
reading; preview counts make omitted passages/summaries explicit, and quotes are
never cut mid-passage. `read_result(result_id)` retrieves the complete reading
without inference; `section`, `start` and `limit` page through its passages,
sections, coverage or reader provenance. `read_file(source_id, ...)` reads exact
original ranges. Passing a completed result to `extract` returns a clear instruction
to retrieve it; a genuine new reading uses the original `source_id` and actual question.
Forwarding does not grant another actor's unrelated files or model history.

Capture observation time remains in result provenance but not the reader's cache
input. JSON metadata is serialized canonically so identical nested/direct reads
can share their original purchase within an owner. Result IDs preserve the actual
source observation and completed reader receipt; retrieval never renews their age.
Reader input excludes capture execution IDs, so identical source text, images and
questions can reuse a completed read across recaptures. Useful screenshot structure
is relevant even when its words are also in text; source capture ranges and remaining
page coverage accompany the reader input. Bookkeeping and full provenance remain in
the original capture receipts.

Tools can consume `tool.service(..., on_event=callback)` events while a service
continues, and `tool.publish(value, key=...)` can publish a partial result to the
calling actor. These are narrow transport/result capabilities. Service events are
recorded before exposure and replay only from completed receipts. Partial-result
files are frozen before publication intent and recovered idempotently after an
interruption. `tool.publish(..., notify=False)` stages an available reference in
the caller's inbox without waking an idle identity. All pending updates join its
next relevant turn; recovery preserves the notification policy. Nested child
publication remains private to its enclosing tool/message package. A
disconnected consumer does not erase accepted service work or
authorize repeating it. Search publishes subsequent useful evidence without a
one-update cap; its final result retains all coverage and failures. Equal attachment
bytes from different paths retain separate immutable provenance. Ordinary results
go directly to their owner. Terra compares new facts with its earlier note and the
outstanding question, and promptly forwards material corrections or missing facts
without waiting for the remaining batch or a repeated question. Routine progress
still does not request a monitoring turn.

The incremental-delivery checkpoint passed 145 offline tests. A real-loop fixture delivered the
second and third useful sources together while a fourth reader remained blocked;
unread captures bought no owner turns, and duplicate evidence produced no extra
update. Three live Terra6.1/medium response probes replayed retained FRMI evidence
without new web/Luna research: the previously missed full result produced a cited
material note in 5.4s, its incremental equivalent in 4.8s, and already-forwarded
evidence produced an empty response in 1.9s. All three requests settled; no proposed
tools executed. These scoped probes do not establish full-run latency or guarantee
Terra will detect every material addition. The later combined FRMI run is reported below.

Portable results and bounded discovery pass 163 offline tests, including explicit
limits/short discovery, fork→lead→Astra transfer, access denial before grants,
native-image preservation, exact message bodies, result pagination, reindexing,
partial/image-only readings and canonical nested/direct reader reuse. A scoped
live check read retained text and one native image once (9.26s). Sol selected
`read_result`, retrieved the saved reading in 0.076s, then recommended answering
without waiting for optional research and cited the result ID. Transfer to Astra
plus deterministic retrieval took 0.213s with no additional Luna purchase. Sol
also corrected a contradictory reader limitation from the retained excerpts.
The initial probe stopped on an overly strict no-tools assertion; its accepted
getter was then continued using the one remaining allowance. All three purchases
(one Luna, two Sol) completed; Astra's receipt/view was checked mechanically, with
no Astra model turn, new browser capture or full FRMI run. These scoped timings
are not an end-to-end research speedup claim.

Message recipients use exact recorded identities first, then unambiguous
case-insensitive aliases (for example `Astra` resolves to `astra`). The final-field
body is unchanged; only the routing metadata is canonicalized. Ambiguous aliases
remain explicit errors, and new identities cannot shadow existing or reserved
names by changing their case.

`scripts/evaluate_reader_effort.py` runs controlled reader-effort experiments from
a local protocol: identical complete source text, question, native images and
reader instructions at medium/high/xhigh/max. `prepare` freezes the protocol and
request bodies without inference. `run` makes the explicitly enumerated fresh
purchases, including independent repetitions; it bypasses result memoization for
those samples while preserving durable purchase IDs and uncertain receipts.
Four requests form each evaluation wave. This experiment budget does not change
runtime concurrency or the maintained reader default. Outputs for source-based
grading omit effort/timing labels; `metrics` exports timing and token usage after
grading. Private captures, protocols, responses and grades belong under local
logs/artifacts and are not packaged or committed.

```sh
.venv/bin/bloom41 --root YOUR_WORKSPACE browser prepare
.venv/bin/bloom41 --root YOUR_WORKSPACE browser setup
.venv/bin/bloom41 --root YOUR_WORKSPACE browser check
```

Setup opens the explicit macOS permission UI. Service requests never request a
grant automatically. `browser probe URL` captures a single page without model
inference. Source updates can require rebuilding and a new OS grant; active helper
bundles are never replaced. `scripts/check_web.py` supports retained capture replay
and an opt-in live local HTML regression.

Owners publish private L0/L1/L2 memory through exact native edits; only continuous
Astra publishes shared memory. Helpers and self-forks cannot approve those writes.
Memory is already a filesystem: `memory/L0.md`, `memory/L1.md`, `memory/L2/*.md`
and `shared/memory/`. Immutable receipts preserve approved revisions; SQLite only
indexes them. File reads see current accepted contents, while the model's permanent
prefix stays pinned until a context boundary. Plans and scratch are ordinary
working files, separate from durable memory and exact `history/` operations.
Compaction is performed by the same owning model, preserves exact owner
instructions and immutable native originals, and refreshes accepted memory only at that
boundary. L2 remains a retrieval index instead of growing the permanent prefix.
Tool results and peer reports do not count as new owner directions or become
protected bulk inputs. Instruction attachments retain their exact source references.
Branches preserve only directions within their pinned parent seed and subsequent
branch instructions. Working defaults are 20k retained tokens for Terra, 250k
after three substantive inputs for owners
(450k pressure boundary), and 500k for temporary branches. These are compaction
thresholds, not lower model capacities; all configured windows remain 1M.
An empty, oversized or non-shrinking optional compaction leaves the original view
active. It is deferred until three new owner inputs or substantial additional
pressure (32k more tokens); unchanged protected material does not trigger a loop.
An interrupted snapshot adoption reuses its completed compaction receipt even
after operator resume. Force requests remain explicit deliberate boundaries.
Terra continuations retain their request identity even when unrelated activity
arrives for the same owner.

Offline tests cover executable CLI exchange,
exact fork seeds, cancellation, auth checks, sender preparation, superseding
queued effects, crash recovery and explicit failed-request recovery. Live
provider transport, native tools and sequential conversation reuse were verified
on an earlier revision, with both requested answers delivered from the same workspace. Retained real Safari
discussion/table/link captures pass replay with full text and native images
preserved. The separate helper builds and its signature verifies. After its
explicit Automation grant, live v4.1 Safari fixtures also passed: whole discussion,
tables, useful links and native screenshots. No production service or gateway
deployment is included.
The subsequent Terra changes were exercised in a fresh sequential live pair on
frozen revision `1b6de69`: FRMI answered in 46m49s / 125 requests and AVGO in
47m23s / 119 requests. Including background work, the recording has 264 terminal
model receipts and zero compactions. This required operator recovery: an empty
post-answer response blocked Astra, and 2m11s of AVGO's elapsed time belongs to
that recovery. The earlier FRMI run also included about ten minutes of operator
downtime. These runs demonstrate reduced model traffic, not a clean uninterrupted
pass or an established latency improvement. That recording predates the actor/wait
changes, supplemental context, accepted empty turns and the current per-source reader.
Background work was stopped after both answers; unstarted jobs
remain retained without replay.

A subsequent fresh FRMI-only run on `af64228` delivered an answer in **51m39s /
160 requests**, then exited normally without operator recovery. All 160 model
requests completed. Against the previous FRMI run, answer time increased 10.4%
and calls increased 28%, despite first Sol work moving from 18m22s to 31s and the
longest tool queue falling from 5m29s to 0.68s. Six model requests overlapped at
peak, 23 empty turns parked successfully, and no sleeps or compactions occurred.
This is one run per revision, with different research choices, not a general
causal performance estimate.

The lead wrote a plan but launched its two forks serially. The first catalyst
report arrived at 35m52s, versus 42m48s previously, but the remaining handoff and
review took 15m47s rather than 4m00s. Five source-file reads failed on permissions
when recipients followed sender/fork paths, and one read targeted a missing
attachment directory; models requested copied evidence and further preparation.
Two model-requested search cancellations left one nested
reader job explicitly uncertain; no effects were replayed. Luna ran 30 requests
and was active during 36m51s (71% of the answer interval, overlapping other work).
That recording predates the current fork continuation, published evidence
references and explicit per-source reader changes; it does not measure their
effect on end-to-end latency.

A bounded planning check on `a4b502d` replayed the recorded Astra setup and exact
FRMI assignment into a fresh workspace, then used `gpt-6.2-sol` at xhigh effort.
The lead wrote its plan and requested price/catalyst forks in the same response;
both branches existed by 14.7 seconds. The lead continued while they ran, and the
price fork created a narrower child at 30.7 seconds. Eight real requests completed
in 43.9 seconds. Ten search and three shell requests were held before execution;
no Astra/Terra inference, research results or final answer were manufactured.
This validates planning and fork continuation, not full research quality or speed.
There was no matched 6.1 control, and the maintained Sol default remains 6.1.
The setup driver needed a bookkeeping fix before any Sol purchase; existing setup
effects were reused. The 43.9-second trial interval excludes that 66.6-second pause.

A separate retained 22 KB presentation took one Luna/medium request: 9.0 seconds
through extraction, four exact validated excerpts, and summaries covering all
omitted ranges. One invalid summary range was rejected without losing coverage. The
same extraction in a second job took 0.17 seconds with no additional model
purchase. This text-only source check does not establish whole-search latency;
native-image projection and independent multi-source/window execution are covered
by the offline fixtures. Both live checks used the committed reader implementation.

A later controlled effort pilot on `755e128` kept the full source, question,
reader prompt and native screenshot identical within each case. Three retained
pages (price history, earnings release and presentation) were read twice at each
effort, for 24 fresh requests. All completed, and provider prompt-cache usage was
zero. Only reasoning effort varied. A source-backed checklist was frozen before
the calls; one assistant graded outputs with effort/timing labels hidden before
joining them to receipts. Scores measure details retained in excerpts or summaries,
not independent verification of the financial claims.

| Luna effort | Median request time | Retained details | Visual structure/coverage | Mean reasoning tokens |
|---|---:|---:|---:|---:|
| medium | 16.5s | 59/60 | 12/12 | 164 |
| high | 25.9s | 56/60 | 12/12 | 738 |
| xhigh | 85.7s | 59/60 | 12/12 | 4,937 |
| max | 174.2s | 60/60 | 12/12 | 8,378 |

All settings retained the six requested closes and all ten presentation criteria.
Medium and high each omitted named permit/financing qualifications in one release
read while retaining its binding-customer-agreement condition. Other misses were
secondary company-name/current-quote details. Every response flagged useful visual
structure and correctly limited screenshot coverage; no invalid quote ranges,
summary gaps or material unsupported claims were found in this audit. One medium
response had a minor page-number description error, retained in the detailed grades.
The maintained default stays medium with screenshots. Max took about 10.5 times
the median latency for one additional checklist item over medium in this small
pilot. Six samples per effort across three related sources do not establish a
general quality ranking or guarantee that medium will preserve every qualification.

A bounded live search/handoff check on `4bb731d`, continued on `ebe3863`, used
ordinary Safari, Luna medium with one native screenshot per read, Sol6.2 and one
self-fork. The successful two-source search completed in 28.25 seconds. Its first
reader overlapped the second capture for 5.69 seconds; useful evidence reached Sol
8.46 seconds before final completion, and Sol started a turn during that interval.
The three fresh reader requests took 12.05, 14.70 and 17.25 seconds. After the fork's
capture/read, the lead's identical one-source search reused both and completed in
0.49 seconds with no new navigation or model purchase. This is a warm-reuse
observation, not an end-to-end speed comparison.

The initial 30-call attempt exposed direct-URL query validation and recipient-case
bugs and did not reach an answer. After fixing those interfaces, a targeted
16-call continuation reused accepted work: Astra opened the evidence file and a
published original, then answered. All 46 purchased requests completed, with no
failed or uncertain model receipts. The last fork/reuse status was delivered after
the answer and remains unread at the allowance boundary. The check therefore
verifies those integration paths, not clean unattended completion or full FRMI
latency. Coordination remained substantial: 23 Sol, 16 Terra, four Astra and three
Luna calls across both attempts. A subsequent offline-verified change suppresses
redundant provisional updates for single-source reads. The final offline suite
passed 122 tests; exact originals and receipt audits remain in the private workspace.

A coordination follow-up on `4a4072f` passed 129 offline tests, including quiet
routine activity across restart, direct Terra consultation, scoped assignments,
plain-final delivery and frozen preparation recovery. Three response-only model
checks retained earlier native histories and images with the updated profiles/tool
schemas. Sol6.2 produced the report directly in its final field; Terra returned no
note instead of objecting to an authorized fork. The fork-failure case proposed a
plan edit, failing that probe's strict no-tools assertion; the edit was held.
All three model receipts completed and no proposed tools executed. None emitted
an empty `send_message` call. One report-probe input also removed a test-only
instruction that had explicitly required such a call to verify recipient casing;
the original forced call is not evidence of voluntary model chatter. This checks
specific decisions, not general delegation quality, a fully quiet agent loop or
an end-to-end latency improvement. Existing workspaces keep frozen instructions
and tool versions until deliberately updated.

A fresh full FRMI run on `73bc57d` used the maintained **Sol6.1/xhigh** default.
The lead wrote a plan, launched price/date and primary-catalyst forks in one
response, and continued its own research. Both forks existed 18.8 seconds after
the first Sol request; a third targeted Texas Tech date check followed. Sol's
integrated report arrived about 17m40s after CLI launch. The initial 250-request
allowance ended after 19m44s without a user answer, blocking Astra's next decision.
A separately recorded eight-request completion allowance used six requests and
1m56s, with no new searches/readers, to deliver the answer and exit normally.
All 256 purchases completed. Elapsed question-to-answer time was **34m18s**, including
**12m38s of prelaunch/operator pause**; CLI-active time through the answer was
**21m40s**. This recovered run is not an uninterrupted benchmark pass or a causal
speedup estimate against the earlier 51m39s run.

Terra calls fell from 59 to six. Luna calls rose from 30 to 151 under per-source
reading (132 from search, 19 explicit extractions); all used medium effort.
Reported total input tokens fell from 6.11M to 5.47M and output tokens from 241,589
to 116,747, so a flat request-count allowance does not compare equal work or dollar
cost across these designs. There were 11 discovery operations, six direct-URL
operations and 149 retained capture records, including seven capture reuses and
23 non-OK/partial captures. Identical reader reuse did not occur in this run.
A completed direct-URL request took 11m44s to produce its first source; this
includes browser lease wait and capture, not a sampled pure lock-wait timer.
This run preceded per-page parallel Safari admission; broad/overlapping discovery
remains an optimization target. No sleeps, compactions, permission denials or rejected native calls were
recorded. One short-file character-range read failed, two shell commands returned
nonzero, and two cancelled searches settled; final receipts had no uncertain work.

A fresh FRMI-only run on `be03faa`, with the same exact question and default
**Sol6.1/xhigh**, delivered its substantive answer in **7m48s** and exited naturally
in **9m40s**, without operator recovery. Its 400-request allowance used **113
requests**, all completed: Astra 13, Sol 57, Terra five and Luna 38. Against the
previous run's 21m40s of CLI-active time through its answer, this observed answer
latency fell **64.0%**. This is one run per revision with different research choices
and call allowances, not an isolated causal estimate or a general quality claim.

The lead launched price and catalyst forks together, 19.4 seconds after its first
request, and forwarded a usable synthesis before optional corroboration finished.
Fourteen discovery searches and two direct-URL operations produced **44 capture
records** (40 OK, two partial, two unsupported PDFs), with four capture reuses.
Search-origin Luna purchases fell **132 → 37** and explicit extraction purchases
**19 → 1**. Existing readings traveled between agents; three `read_result` calls
retrieved them without inference. No exact reader-purchase cache reuse occurred.
Luna's median call was 11.45s and maximum 17.04s. Reading workload fell substantially;
individual call latency was similar to the previous run.
Total reported input tokens fell 5.47M → 4.81M and output tokens 116,747 → 56,170;
input tokens are not a dollar-cost calculation.

Local tool queue maximum was 0.877s; browser page admission had a 7.85s median
and 111.43s maximum. There were no sleeps, compactions, rejected calls or attachment
access errors. Two shell commands returned nonzero: a PDF download was denied access
to OpenSSL's configuration, and a later edit used a wrong relative working path.
All 115 completed jobs and one cancelled job settled. The cancellation exposed a
remaining boundary: four queued browser pages started after the worker was
cancelled, and its receipt settled 107s after
cancellation. The answer also preceded natural shutdown by 112s, with seven new
model requests after delivery for specialist packaging and closure. These remaining
costs are recorded separately from answer latency; no runtime fix was applied during
the benchmark. Original requests, final-field answer, citation attachments and
terminal receipts were checked, and the activity export contains all 3,935 receipts.

The exact AVGO follow-up then continued that completed workspace on `2121d64`
(documentation-only changes since the FRMI runtime). Astra and the same Sol owner
reused their native histories, files and source grants. AVGO answered in **9m33s**
and exited naturally in **9m34s**, using **61 new requests**: Astra nine, Sol 31,
Terra four and Luna 17. All 61 requests and 70 jobs completed; there were no model,
tool or shell failures, sleeps, compactions, cancellations or post-answer purchases.
The retained FRMI prefix stayed unchanged, bringing the combined history to 174
completed requests. The previous AVGO run took 45m12s after subtracting recorded
operator recovery; the observed answer latency fell 78.9%. Different preceding
FRMI histories, research choices and multiple harness changes limit that comparison.

The first AVGO Astra input already contained 12 saved FRMI reading IDs. Three core
FRMI readings were forwarded again; no prior captured page URL was recaptured and
no prior FRMI document bytes were reread by Luna. The lead launched price and
catalyst forks together, and three `read_result` calls retrieved saved AVGO readings.
Six discovery searches and two direct-URL operations produced 19 capture records
(17 OK, one login-required, one empty). All 17 Luna calls included native images;
their median was 11.00s and maximum 14.28s. Exact reader-purchase and browser snapshot
cache hits were zero: reuse came from retained evidence, not new capture/extraction.

Browser admission peaked at 21.50s and local tool queueing at 1.30s. Remaining time
was concentrated in owner decisions and writing: Sol's longest call was 81.13s and
its largest text input estimate 226,605 tokens. The AVGO phase reported 6.19M input
tokens across repeated calls and 41,409 output tokens; cached prior evidence still
contributes to inherited context, so fewer research calls do not imply proportionate
input-token savings. The combined activity export keeps both case views and the
real idle interval between them, with AVGO selected by default.

A user-inbox answer does not terminate other agents' outstanding work. Inspect
the inbox and run status separately. An operator-stopped evaluation retains unfinished work
for an explicit later continuation.

Tool-result redaction takes one credential snapshot per value. Sender preparation
is durable and reused while extraction is pending; repeated scheduler ticks do not
rebuild the same result or change its frozen supporting-file revisions. Missing or
edited derived result snapshots are restored from their immutable originals.

Tool source can declare `INTERACTIVE = True` for short control or file operations.
The scheduler reserves one of its four local launch places for these jobs and admits them
first, preserving FIFO order within each class. Bundled message, read/edit, cancel,
fork and agent-creation tools use this declaration; search, extraction and shell
work share the other three places while executing locally; remote waits release
that budget. This is scheduling metadata, not API authority
or a latency guarantee: message preparation can still await selected evidence.
Existing frozen tool versions retain their original declarations.

Actor scheduling prioritizes direct owner input, then runnable owners, forks and
context, then routine Terra activity. All ready identities may start; each identity
has at most one active turn. A completed empty response parks without an outgoing
message. Later real input wakes it; no shell timer or polling purchase is needed.

Model/browser API waits release the executor's local tool launch budget, including
waits inside nested tools. This lets extraction and calculation launch while other
tools await remote work. Local execution still has a four-worker launch budget
with one reserved interactive place. External completions may overlap that budget;
it is not a model concurrency limit or a hard total-process cap.

Independent model API requests start without a global or per-profile concurrency
slot limit. A lock applies only to duplicate callers using the same request ID.
The allowance check and durable purchase intent occur together before awaiting
the provider, so concurrent requests still respect the total call allowance.
Request deadlines, terminal receipts and protection against uncertain replay remain.

To inspect a completed run without starting the harness:

```sh
.venv/bin/python scripts/profile_run.py \
  --workspace logs/TASK/RUN/workspace \
  --run-directory logs/TASK/RUN \
  --out artifacts/profiler/NEW_RUN \
  --details
```

The exporter checks the read-only index against every journal original and writes
an interactive operation timeline, a Chrome trace, an overlap-aware timing summary
and explicit causal links. Optional detail files retain visible requests, responses
and results in a compact view. These outputs
can still contain task content; they are local diagnostics, not a public export.
Original receipts and payloads are unchanged. Outputs must be outside the runtime
workspace; use a fresh destination for each source run.

Timings are elapsed receipt intervals, not sampled CPU time. Browser lease waiting
is included in the service interval because it was not separately timed. Inbox
waiting ends at the consuming turn's start. Supervisor `*-process.json` start/end
receipts distinguish runner downtime when available; their absence does not imply
an operator pause. Actor rows in the viewer are collapsible display groups and
include idle gaps. The complete Chrome trace remains available independently of
the inline view; the latter loads a pinned visualization component from its CDN.
An operator-declared recovery delay is shown separately when a journal recovery
record supplies its start and a context-resolution receipt explicitly links back
to it. Unresolved recovery records do not invent a completed duration. The timing
summary keeps recovery time distinct from model activity, including overlaps.
Jobs still prepared at the last receipt appear as unfinished queue intervals,
without a fabricated admission or completion. Per-question queue totals are
clipped to the question's answer boundary.

For the full browser viewer, use the lane-based timeline, event ledger and side
inspector adapted from the earlier Bloom explorer:

```sh
.venv/bin/python scripts/build_profiler_site.py \
  --workspace logs/TASK/RUN/workspace \
  --run-directory logs/TASK/RUN \
  --out artifacts/profiler-site/NEW_RUN
```

Serve that directory through an appropriate authenticated static origin and open
`v41.html`. Model and tool payloads load on selection. The complete receipt list,
explicit dependency links, exact model inputs/outputs and time/event bookmarks
remain available. FRMI/AVGO views end at their answers; Full run includes later
activity. Turn and service envelopes are optional, so idle time is not presented
as a solid agent-activity bar. Derived supervisor boundaries are labeled separately
from original journal receipts. Generated data remains private and outside Git.

For v4.2 recordings, add `--template v42`. The viewer adds historical-review
checkpoints and delivered reports, accepted Markdown diffs, recall coverage and
purchase reuse, per-request provider cache credits, and checked context handovers.
It keeps the original lane timeline, native model inspector and receipt deep links.
The transport filenames remain `v41.*` for compatibility with the existing protected
archive service; the page/data identify the v4.2 template.

Optional `--metadata FILE.json` accepts a title, description and explicit
`sessions: [{started: "ISO timestamp", ended: "ISO timestamp"}]` from run receipts.
Only those records identify runner pauses; ordinary idle gaps are not classified
as operator downtime. Declared pauses overlapping recorded model requests are
rejected. Reports being delivered/consumed and proposals actually being applied
are separate states, without inferring a semantic verdict from free text.

Run `.venv/bin/python scripts/check.py` for the offline checks. CI runs them on
macOS (real sandbox) and Linux (explicit trusted-tools fixtures), then builds the
distribution. Neither CI nor the demo needs live provider credentials or browser
permission grants.

Use `--browser-root EXISTING_PROJECT` to reuse its already prepared and granted
Safari helper with a fresh `--root`. Only the native helper/lease lives there;
captured sources, agent history and receipts stay in the new runtime root.

Fork creation now returns a completion result to its parent, so one native fork
call can be followed by more planning without waiting for the child report.
Journal appends index only the new event after the original is durable; complete
scans remain for external changes and recovery. File/directory fsync is retained.
Workers acknowledge graceful cancellation, including nested invocations. Accepted
model/service work keeps an uncertain job receipt until it settles; a late terminal
receipt can reconcile acknowledged cancellation. Unacknowledged child shutdowns
and uncertain external effects remain explicit.

Large new API requests, responses and transport traces use lossless shared JSON
fragments under `artifacts/payloads/`. Repeated history, evidence and image bytes
are stored once; original hashes, full responses and receipt identities stay
unchanged. Every reconstruction is checksum-verified. Small objects and legacy
raw objects remain readable. This saves disk space, not provider tokens.

`bloom41 --root WORKSPACE storage status` reports logical and physical sizes.
For a stopped workspace, `storage pack` verifies each selected API/history payload
before retiring its redundant raw file. It rejects an active runtime lock. Use
`storage materialize` before rolling back to a release without the packed reader;
this restores exact raw objects and selects raw writes for subsequent calls.
Failed/uncertain purchase receipts and stream diagnostics are retained. No model
call is made by storage maintenance, and no historical request is regenerated from
changed prompts or code.
