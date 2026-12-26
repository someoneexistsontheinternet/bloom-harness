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

Long-lived semantic continuity, large historical recall quality, repeated 350k
handovers and full FRMI/AVGO answer quality remain separate validation targets.
Shadow handover stays opt-in. No browser was launched by this fixture.
