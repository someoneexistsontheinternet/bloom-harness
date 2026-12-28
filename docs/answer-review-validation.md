# Concrete answer review validation

Runtime b8105ea was frozen for fresh FRMI run local-20261229_033553_554496.
Question, model/effort settings, context windows, evidence mode and six Safari
slots match the preceding unchanged repeat. Astra/Sol guidance and the concrete
answer-review protocol are the intended changes. No expected answer was seeded.

## Observed exchange

Astra proposed answer13175 with the shared findings snapshot and its public
editorial choices. Sol requested three changes: express the lack of intraday
attribution evidence accurately, qualify the summary's Amazon-reinforcement
claim, and describe the opening as the best-supported explanation. Astra applied
the changes in answer13795; Sol explicitly agreed; Astra consumed that assessment
and published the exact second candidate. Actual review inputs contained both
the candidate and findings; the publication input contained the agreement.

The accepted-proposal-to-publication interval was 117.682 seconds. An earlier
attempt used an older shared findings snapshot and was rejected, causing an
additional repair before that interval. No idle answer-review reminder fired.

| Measure | Result |
|---|---:|
| First final answer | 17m56s |
| Full runner lifetime | 19m44s |
| Initial provider overload cooldown | 5m18s |
| Answer time less that cooldown | 12m38s |
| Physical model requests | 235: 234 completed, 1 explicit overload |
| Unsettled or uncertain purchases | 0 |
| Owner cache | 87.821% |
| Reported uncached owner input | 559,852 |
| Tool receipts | 291 completed, 3 failed; all terminal |
| Fork prefixes | 6/6 exact |
| Launched investigation cards | 2 reviewed, submitted and accepted |
| Optional backlog | 1 deliberately unlaunched follow-up |
| Browser cleanup | 99 leases released; 6 owned windows closed automatically |
| Original Safari windows | running:3 before and after |
| CLI exit | 0 |

Subtracting the provider cooldown is arithmetic accounting, not a controlled
estimate of a hypothetical run. The preceding repeat used 597,922 uncached owner
input tokens and delivered in 8m39s. More explicit review cost time despite fewer
reported uncached tokens; one stochastic pair does not isolate its causal effect.

## Semantic result

The review produced real pre-publication corrections. It did not restore the
construction-capital explanation. Sol explicitly accepted omitting the capital-light
strategy because it was not established as an additional rally catalyst. The scope
judgment is now visible and challengeable, but the coverage problem remains.
November 11 also remained unresolved; the inspected public contributions and saved
readings did not develop a CoreWeave/sector explanation. Agreement is not proof of
complete investigation or good selection of explanatory context.

## Corrections and verification scope

The live failures were a malformed file-edit replacement, an overly strict
findings-forwarding restriction, and the stale findings reference. A separate
missing-message-note rejection was repaired. Original failure receipts remain intact.

After the run, findings forwarding was corrected: a copy to a fork remains an
ordinary authorized attachment; only the persistent lead's copy to Astra advances
its finalization findings revision. A regression recreates that fan-out. A second
case freezes the user-instruction epoch before inference, so instructions arriving
during candidate generation cannot silently legitimize an older draft. Epoch
lookup uses the rebuildable SQLite projection and avoids materializing the entire
message history repeatedly during pending-review scans.

The initial implementation passed 620 offline tests. The forwarding and epoch
corrections passed 48 focused checks and the full 622-test suite in 131.71s; the
22 answer-review tests were rechecked after the final equivalent epoch-query
optimization. Compilation, Ruff lint/format, JS syntax and a scripted-flow profiler
export passed. These narrow post-run corrections were verified offline, not by
another paid FRMI rerun. The frozen live release was never modified.

Exact artifacts are identified in notes/v42-answer-review/run.json:
answer-review-audit.json, answer-review-walkthrough.md, board-audit.json,
delivery-audit.json, coverage-audit.json, comparison.json, original journals and
payloads. The TXT answer and v4.2 profiler preserve the delivered text and actual
revision/assessment/publication sequence. The Answers view separates agreement,
consumption and publication, and verifies the published body against the draft.
