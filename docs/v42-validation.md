# Initial v4.2 validation

Tested on the dedicated `cli-v4.2-experimental` branch. V4.1 and `main` were not
merged or changed by this implementation.

## Offline coverage

The full local suite passed **535 tests** in 90.44 seconds after the live-discovered
review-delivery fix. Lint, formatting and explicit changed-file compilation passed.
The built wheel includes the new tools, role profiles, code and migration manifest.
The two scheduler tests were subsequently corrected to explicitly permit scripted
tools on Linux and synchronize on actual delivery instead of a 250 ms assumption;
all eight focused shadow tests passed afterward.

Coverage includes original/changed task criteria, stale proposals, actual report
consumption, memory authority, read-only reviewers, exact native checkpoint pairs,
retirement/reactivation, index rebuild, recall reuse/timeouts, context catch-up,
delivery during a shadow check, crash recovery and custom-tool preservation.

## Live fixture

A browser-free synthetic release task required keyboard-only navigation and
screen-reader labels. Supplied fixture evidence passed only keyboard navigation;
screen-reader labels were explicitly untested. The evaluator replayed initial
Astra/Sol setup. Task definitions, historical reviews and application used real
configured model turns and normal tool workers. Recall reuse and context handover
were explicit control phases, followed by a normal owner continuation.

The first attempt exposed a real defect: a reviewer recognized the missing
requirement, called `finish_branch`, and omitted the final-field report. Retirement
hid the missing return. The evaluator failed; the task remained active. After the
fix, the same workspace resumed without adding budget or replaying completed
purchases. Original failed-attempt artifacts remain preserved. Missing-report
repair keeps retirement pending and asks for a new final message; it never copies
an explanation note into a report.

Observed outcomes:

- The historical reviewer rejected completion under the original two requirements.
  Sol consumed the report and retained the active task.
- A later authoritative change permitted a keyboard-only release. A second review
  accepted the revised scope while retaining the untested screen-reader follow-up.
  Sol applied the exact reviewed revision.
- Repeated recall made **one initial Luna purchase, zero on the repeat**.
- Checked handover reduced working history from **18,517 to 6,133 tokens**. The
  normal continuation retained why scope changed, the actual passing test and the
  still-untested requirement. The live trigger was forced at this smaller size;
  this is not a 350k-context stress result.
- **38 physical model calls completed**, with no failed/uncertain purchases or
  unsettled tools. Both review branches retired. The authored-delivery audit passed.
  Profiles: 4 Astra, 20 Sol, 13 Terra, 1 Luna. These include two Sol-profile shadow
  checks and the original failed attempt's completed calls.

Active evaluation time was **5m21s**, excluding a 4m50s implementation pause. This
is a small mechanics fixture, not a comparison of full research answer speed.

## Cache, storage and limits

Provider receipts reported **369,568 input tokens**, of which **115,200 were cached**
and **254,368 uncached**, plus **10,752 output tokens**. Both first reviewer requests
preserved the parent instructions, native tools and inherited input exactly. The
first reviewer received no cache credit; the second received 7,168 cached tokens,
including 1,469 history tokens. Later turns also received history cache credit.
Exact prefix preservation works; provider cache placement/retention is variable.
The implementation does not promise 100% cache hits.

The fixture workspace used approximately **16.1 MB**. Lossless payload storage
represented 8.35 MB of logical payloads in 1.06 MB of stored blocks/manifests
(2.02 MB allocated). Rebuilding 894 journal events took 0.234 seconds; median local
FTS query latency over 30 reads was 0.43 ms. These are small-workspace measurements.

Long-lived semantic continuity, large historical recall quality and repeated 350k
handovers remain separate validation targets. A fresh FRMI trial follows below;
AVGO has not been rerun on v4.2.
Shadow handover stays opt-in. No browser was launched by this fixture.

## Full FRMI research trial, December 27

The user requested the original full FRMI question on v4.2. Run
`local-20261227_203542_517814` used frozen `61b498c`, a fresh workspace, the unchanged
Astra/max, Sol 6.1/xhigh, Terra/medium and Luna/medium profiles, six native Safari
capture slots, 1M windows and a 400-call allowance. It received no prior answers,
captures or benchmark-specific hints. Shadow handover was enabled at 350k, without
forcing a smaller threshold. There was no arbitrary answer deadline or retry.

- A preliminary user update arrived at **5m17s**, the marked answer at **12m13s**,
  and natural shutdown at **14m38s**. These times start at the CLI launch. The
  question waited **4m21s during operator preparation** before launch; the profiler
  retains and shades that interval separately.
- **191/191 model purchases and 225/225 tool jobs completed**; no failed, uncertain
  or unsettled purchases, blocked turns or incorrect task origins. All **19**
  declared delivery intentions were delivered. CLI exit was zero.
- Two Sol investigation forks preserved the exact parent instruction, tool and
  input prefix. Their reports were consumed and both retired. Astra did its own
  comparative-price work and incorporated Sol's contractual and financing work.
- The answer retained the customer-built-facilities/lower-capital mechanism,
  contract-status qualifications and year-end site-lease condition. It mentioned
  the November 11 broader technology rebound, but omitted the specific CoreWeave
  comparison. Astra had calculated and sent CoreWeave's **24.71%** same-day move
  to Sol at receipt **5085**; that comparison remained in the final request,
  **9025**. This is loss of explanatory detail at synthesis, not missing delivery.
  The run did not establish an earnings-news explanation for the sector rebound.
- Three Markdown L1 writes occurred. Neither owner closed its task entry; no
  historical task review or recall was requested. Peak context was **172,186**,
  below the handover threshold. This is full research integration evidence, not
  additional validation of task closure, recall or a 350k handover.
- All **57** page leases released and all six owned capture windows closed; the
  three preexisting windows remained. Source capture was imperfect: of 49 records,
  38 were successful, seven failed, two were unsupported PDFs, one was empty and
  one partial. Navigation/document-change guards and one helper variable error
  remain visible. Successful tool completion does not imply every page succeeded.

The prior bug-fix-only FRMI trial answered in **9m13s**, with 214 purchases. This
trial used fewer purchases but took three minutes longer to answer. Different
investigation paths and evidence coverage prevent a causal performance claim.
The longest tool queue before the answer was **0.92s**; the longest model request
in the entire run was **52.0s**. Luna's median was **12.6s**, maximum **21.7s**.
There was no multi-minute blocked purchase in this recording.

Provider usage was **5,799,329 input**, **2,356,224 cached input (40.6%)** and
**69,436 output tokens**. Astra's cache share was 62.6%; Sol's was 42.4%. Both
first fork requests received zero cache credit despite exact inherited prefixes.
Cache-compatible construction is verified; reliable first-fork cache reuse is
still not demonstrated. Packed payloads represented **279.17 MB** of logical data
in **18.39 MB** of blocks/manifests, without raw duplicate copies.

The v4.2 viewer exports all 10,180 original receipts and distinguishes the progress
message from the explicitly marked answer. Full-session metadata can explicitly
shade prelaunch setup; partial manifests do not invent missing execution time.
Eighteen focused profiler tests, compilation, lint and native Safari inspection
passed. The frozen runtime and its index were unchanged by export. Private
artifacts include the exact answer TXT, delivery audit, source failures, cache
receipts, timings and full protected profiler; none are checked into Git.

## Cache affinity and append-only updates, December 27

Frozen implementation `e64d1f0` was tested in
`local-20261227_214409_441102`. The user explicitly deferred synthesis changes
and requested stable cache affinity with new instructions appended to history.

The adapter now records durable owner-family affinity and distinct actor thread
identities, sends the Codex session/thread headers and cache key, and pools HTTP
connections by authenticated principal. Normal owner catalog changes and accepted
role updates append input messages while native instructions and tools stay pinned.
Reader repair appends its correction too. Legacy purchase replay keeps its original
routing/body; recorded inputs, outputs and uncertain purchases are not rewritten.

**548 offline tests passed**, along with lint, formatting and explicit changed-file
compilation. Focused cases cover concurrent routing isolation, owner/fork sharing,
different-owner separation, restart, old receipt reuse, reader ordinal recovery,
pool closure/account separation, owner tool changes/reversion, contract sync and
unchanged fork authority. The paid-probe driver itself also passed with a mock
transport before live execution.

The live probe made exactly **12 real Sol 6.1/xhigh calls**, all completed, in
about **34 seconds**. It used **94,096 input tokens and 60 output tokens**. Each
arm had two parent → response-inclusive fork → appended-instruction sequences;
the arm order reversed in the second repetition. Both arms pooled connections.
The control omitted affinity headers/key; the fixed arm supplied them. Native
tool use was disabled consistently for this synthetic continuity check, and no
tools, browser operations or user messages executed.

| Stage | Unkeyed control: cached input | Stable affinity: cached input |
|---|---:|---:|
| First fork, repetition 1 | 5,504 / 7,975 (69.0%) | 7,456 / 7,980 (93.4%) |
| First fork, repetition 2 | 0 / 7,975 (0%) | 7,456 / 7,980 (93.4%) |
| Appended instruction, both repetitions | 5,504 / 8,014 (68.7%) | 7,905 / 8,019 (98.6%) |

Every parent/fork and fork/update input prefix and non-input prompt setting matched
exactly in the original physical purchase receipts. All six fixed responses echoed
their expected cache key; each owner's key was shared with its fork, while thread
IDs stayed distinct. Some fixed responses omit item-level token attribution, so
missing attribution is not reported as zero history reuse. The total cache credit
extends beyond the instruction/tool-only credit seen in the control.

This small, counterbalanced test supports the affinity fix. It does not establish
full-research latency, large-context hit rates or a guaranteed hit for every future
request. It compares the affinity bundle with pooled unkeyed requests; it does not
isolate the individual header, body-key or pooling contribution. Shared initial
role instructions were already warm in some parent calls, so the meaningful
comparison is fork/update reuse, not cold-start timing. No further FRMI run or
synthesis-prompt change was made.

## Search discovery repair

The earlier FRMI audit's seven failed content captures omitted a separate failure
class: all nine query-based searches produced zero candidates despite retained
Google text containing actual results. Live inspection reproduced the cause:
the old selector matched nine result anchors, but their `google.com/goto` URLs
were all rejected as Google navigation links.

The repaired extractor preserves known opaque redirects for ordinary browser
navigation, without guessing their encoded targets. Explicit HTTP(S) destinations
are unwrapped and deduplicated. Genuine empty results are distinguished from
blocked pages and unrecognized extraction, with diagnostics retained outside
model-facing evidence. Partial discovery keeps its useful candidates.

On the same live pages, old → new extraction was **0 → 9** for the broad Fermi
investor-relations query and **0 → 6** for a documentation query. A separate ordinary
search/capture followed a discovered redirect to ChartMill, retaining **8,829 text
characters and one native image**. All three preexisting Safari windows remained;
the owned probe window closed. These checks purchased zero model calls.

All **558 offline tests** passed, with lint, formatting and changed-file compilation.
The first live probe used unsupported screenshot height 768; the diagnostic was
corrected to supported height 512 and rerun in a separate workspace. Its original
failure and successful extraction comparisons remain retained. No native helper
bundle or role prompt changed. The fresh FRMI evaluation is recorded separately.


## Fresh FRMI after discovery repair and redirect follow-up

Fresh run `local-20261227_231827_496925` used frozen `c778159`, the unchanged
question and byte-identical role profiles. No prior answer, source capture or
benchmark hint was seeded. Astra/max, Sol6.1/xhigh, Terra/Luna medium, 1M windows,
six browser slots and the 400-call ceiling remained unchanged.

- **23/23** ordinary queries returned candidates (**116 candidate entries**, not
  necessarily unique); the previous broken run had **0/9**. Discovery and content
  capture are audited separately.
- The answer reached the user at **10m56s**; research/background shutdown took
  **12m44s**. All **341** physical model requests completed, with **363 completed
  tool jobs and one explicit extraction-range failure**. All recorded delivery
  intents were delivered, with no untracked authored turns or unresolved sends.
- Actual provider usage: **9,674,805 input**, **7,279,625 cached** (**75.24%**) and
  **124,951 output tokens**. Every fork retained exact native instructions, tools
  and inherited input. First-request cache credits were **77.3%, 77.7%, 96.1%,
  94.4% and 98.7%**. This workload differs from the broken-discovery baseline; it
  is not a controlled latency/cost comparison.
- The answer retained the customer-build/lower-capital mechanism, management's
  illustrative one-third comparison and the depressed price baseline. It still
  left November 11 unexplained; discovery repair does not establish solved
  investigation/answer coverage. No synthesis guidance was changed.
- Original CLI exit was **2**, not a clean run: five owned windows were preserved
  after navigation/lease failures. Four were claimed on a Google intermediate
  page before its publisher redirect; the fifth hit unavailable JavaScript state
  during a PDF navigation. Four losses occurred within the first minute, leaving
  only two healthy capture windows for most of the run. Original receipts and
  the failed cleanup audit remain intact.

The follow-up waits through Google result hops and destination settling before
claiming the document. A transient read failure during commit can be reread
within the original deadline; accepted navigation is not repeated. Native helper
bundles and ownership checks remain unchanged. Focused tests cover redirect
settling, transient reads, deadlines, cancellation and preserving foreign leases.

Browser-only replay of **all five original failing URLs** passed with two concurrent
owned windows; four HTML captures retained native images, and the PDF destination
was navigated/leased without claiming PDF text extraction support. The probe
closed both windows and returned to its original count. Independently verified
destinations, intact anchors/layout and exact native guards then allowed explicit
cleanup of the original five windows, restoring the **three preexisting windows**.
Those recovery receipts are separate from the failed run. No further model
purchases or full FRMI rerun were made for the follow-up fix.

Follow-up verification: **564 offline tests passed**, including the 33 focused
fixed-slot cases; lint, formatting and explicit changed-file compilation passed.
The public profiler uses the original frozen run and labels its exit-2 cleanup
failure; the later recovery is not presented as a clean original shutdown.
