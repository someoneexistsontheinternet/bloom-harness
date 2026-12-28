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
