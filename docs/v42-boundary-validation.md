# Delivery, card handoff and Safari boundary validation

Source bda03cd on cli-v4.2-experimental; frozen run local-20261228_153103_268720. All role profiles, configured models/efforts, 1M windows, question text, six Safari slots and used-markdown evidence mode match the preceding Astra-review run. No financial/domain prompt changes or operator coaching. V4.1/main and the active native helper were unchanged.

## Implemented and tested

- Repeat send preparations preserve every recipient when frozen arguments and attachment payloads match. Incompatible batches require explicit intent; they do not silently fall back to one pending recipient. Each recipient settles independently. Explicit new-target redirects have receipts. Unused preparations are visible in sender context/receipt files and make the delivery audit incomplete.
- New cards get bounded idle-handoff recovery: one worker check after an idle ordinary report, then one lead escalation if unsubmitted. A consumed submission without a decision gets one lead check. Pending jobs/consultations wait normally; no automatic semantic acceptance or polling loop. Ignored checks remain explicit in CLI status. Historical cards retain their recorded policy.
- A committed Safari destination gets its document lease while loading, separately from capture readiness. Accepted state/claim operations drain on cancellation/timeout. Modified tabs and foreign leases remain protected; no accepted navigation is replayed. No native bundle update or new permission grant was required.

600 offline tests passed in 114.43s, including 87 focused boundary checks. Explicit changed-file compilation, Ruff lint and format passed. Real Safari probes verified a redirected streaming-page timeout, cancellation during an accepted state read and later slot reuse; before/after window state was running:3. A normal live search/text/native-image preflight also passed. Both browser probes purchased zero model calls.

## Fresh FRMI result

| Check | Result |
|---|---|
| First user answer | 660.232s / 11m00s from runner start |
| Full runner | 1315.139s / 21m55s |
| CLI exit | 0 |
| Physical model requests | 316; 315 completed, 1 explicit overload failure |
| Outstanding model purchases | 0 |
| Tool receipts | 405 completed,4 failed; all terminal |
| Initial answer copy | Same body delivered to user and Sol; exact body verified in Sol's actual input |
| Review outcome | Sol identified a missing TTU lease-termination consequence; Astra sent a user addendum |
| Active investigation cards | All 3 reviewed/submitted/accepted |
| Optional backlog | 1 deliberately unlaunched follow-up; no abandoned active card |
| Pending message preparations | 0; 16 delivered, 5 explicitly redirected |
| Delivery audit | Complete; no unresolved or untracked authored turn |
| Fork prefix integrity | 11/11 exact inherited instruction/tool/input prefixes |
| Owner cache | 91.005%; 7,140,321 of 7,846,045 input tokens |
| Browser cleanup | Automatic; all owned windows closed, original running:3 restored |
| Quarantined windows | 0; no operator cleanup |
| Compaction/shadow adoption | 0 |

The new idle-handoff checks were not needed during this rollout: the agents eventually used the ordinary reviewed-submission/acceptance path. Their specific recovery paths were exercised offline, including an ignored reminder, bounded escalation, reindex and legacy-policy retention. Do not attribute natural live closure to an untriggered recovery check.

The known repeated user+Sol preparation failure is covered by focused real-loop scripted regressions, including note repair and restart. The live run verifies actual answer delivery and downstream feedback. The original run's failed receipts were not replayed or rewritten.

## Content and remaining friction

This answer retained both the November 11 CoreWeave/AI-sector backdrop and the customer-built-data-centers/lower-construction-capital explanation. Sol's review copy produced a specific risk correction, delivered in the user addendum. One stochastic run does not establish that a boundary fix alone caused the improved content.

The run still incurred protocol friction. An Astra worker held incompatible ordinary-send and formal-submission preparations; the guard surfaced ambiguity rather than silently dropping a recipient. It explicitly redirected preparations via Terra and then delivered a fresh formal submission. These outcomes are recorded (including redirected preparations), not counted as deliveries to the former recipients. The interface could make this explicit recovery easier. No analytical prompt or new message-selection interface was added during the run.

Four tool failures were explicit and handled: two unavailable file paths, one memory update rejected for a newer relevant instruction, and one attempted card acceptance before consumption of its reviewed submission. The guardrail rejections were not silently forced through.

An optional historical memory review received server_is_overloaded with a 323-second retry hint after the user answer. The authorized bounded retry completed; the original failure remains terminal and non-uncertain. The cooldown and subsequent memory bookkeeping extend total shutdown beyond the first answer/addendum. No model slot gate or browser queue caused that cooldown.

Compared with the preceding run, owner cache percentage rose from 88.556% to 91.005%, while uncached owner input rose from 496,815 to 705,724 because this run did more owner work (129 physical owner calls versus 78, including the failed attempt). This is not a cost-reduction claim. The first answer moved from 9m32s to 11m00s; the full 21m55s includes completed review/closure work and the provider backoff.

## Reproduction and evidence

- notes/v42-boundary-repairs/run.json records exact question SHA, source, profiles, commands and outputs.
- logs/v42-boundary-repairs/local-20261228_153103_268720/release is the immutable runtime source. Source-manifest validation passed. No previous-answer artifact access was observed.
- frmi-answer.txt and user-responses.txt preserve delivered text with resolved citations.
- boundary-audit.json proves copy delivery/consumption, settled preparations, board statuses, exact prefixes and automatic cleanup.
- board-audit.json / board-walkthrough.md retain original historical assessments and lead decisions.
- delivery-audit.json retains rejected authored attempts as failures; complete does not falsely mean every attempted body was sent.
- browser-regression-probe.json and browser-preflight.json record the zero-inference native checks.
- audit.json, calls.json, branches.json, comparison.json and original journal/payloads retain timing and outcomes.

The implementation and 600-test check are committed. No evaluation remains active after shutdown. The protected trace is published separately with the existing login and old recordings preserved.

## Unchanged repeat — December 29

At the user's request, `local-20261229_023852_536642` repeats frozen `bda03cd`
in a fresh workspace. All 204 source files, the exact question, role profiles,
model settings, evidence policy and browser concurrency match the successful run.
No expected-answer material or new analytical steering was supplied.

| Measure | Previous run | Repeat |
|---|---:|---:|
| First complete answer | 11m00s | 8m39s |
| Full runner lifetime | 21m55s | 10m06s |
| Physical model requests | 316 | 293 |
| Owner calls | 129 | 99 |
| Owner cache | 91.005% | 90.006% |
| Uncached owner input | 705,724 | 597,922 |
| CLI exit | 0 | 0 |

All 293 model requests completed; 376 tool jobs completed and one file read failed.
The historical reviewer requested a nonexistent local `work/plan.md`. One Astra
message was rejected for lacking its public note and then repaired; the original
rejection remains an explicit failure receipt. There were no unsettled purchases,
unresolved deliveries or unused preparations. All 18 preparations delivered.

The exact answer copy reached Sol and was present in its actual input. All three
launched cards completed historical consultation, submission and lead acceptance;
one low-priority intraday follow-up stayed deliberately unlaunched in backlog.
All eight fork prefixes matched. All 140 opened page leases released and the six
owned capture windows closed automatically, restoring the original three windows.
All 26 discovery searches returned candidates. No compaction or shadow promotion
occurred. The new handoff reminders again did not fire; these live completions do
not replace the focused tests of that recovery path.

**The stronger answer coverage did not repeat.** November 11 remained unexplained.
The inspected queries and public contributions did not develop a CoreWeave/sector
hypothesis; a CoreWeave entry in a saved holdings table was unrelated to that
explanation. Astra's answer input contained no CoreWeave mention. This is a gap in
investigation, rather than the disappearance of a developed sector finding.

Separately, the news worker reported that Amazon was expected to build its own
data centers. That passage and a capital-light-model summary reached Astra's
final-answer input, but the answer omitted the construction responsibility and
its capital implication. The fact survived handoff; final synthesis did not
preserve or develop it. Sol initially returned an empty response after receiving
the answer, then confirmed it after finishing positioning checks. Neither omission
produced a correction or user addendum.

This repeat supports the observed delivery, closure and browser cleanup behavior,
while leaving answer coverage inconsistent. The previous run's 323-second provider
backoff also makes full-runtime comparisons unsuitable as a pure behavior-speed
measurement. Two stochastic trials do not establish a reliability rate or show
that a particular fix caused the content differences.

Exact metadata is in `notes/v42-boundary-repeat/run.json`; its artifact directory
contains `summary.md`, `comparison.json`, `coverage-audit.json`, receipt audits,
TXT responses and the v4.2 profiler. The repeat recording is published separately;
earlier recordings and existing authentication remain intact. No runtime code or
prompt was changed after observing this result.
