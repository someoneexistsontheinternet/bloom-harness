# Astra historical-review FRMI evaluation

Source: 5c7c98dfd58099b3fc755547fbd2c7d27288f185 on cli-v4.2-experimental. Run: local-20261228_133825_685572. Original question unchanged; fresh empty research workspace. Astra/max, Sol 6.1/xhigh, Terra/Luna medium; 1M windows; six Safari tab-mode slots. Expected findings were not seeded into the agents. Frozen source manifest unchanged. No model-facing runtime/tool/profile/lib benchmark terms or previous-answer artifact access found.

## What changed and why

Message-only Astra turns previously bypassed explain_self because the guard depended on native tool calls. Fresh CLI workspaces now record a policy requiring a public note in the final-message YAML header, beside the actual message. Native tool batches retain their existing note. Empty responses still park. Missing notes/bodies get explicit failed delivery receipts and repairs; original output remains recorded. Notes document declared observations/purpose, not proof of effort or a semantic correctness guarantee.

Continuous Astra is guided to ask a brief earlier-framing self-fork to challenge assumptions and investigation scope, while useful work continues. Current Astra owns the decision. New historical checks return an assessment before retirement; a blocked check notifies the parent without replay. Prepared draft routing now survives intervening tool turns/note repairs. These changes introduce no financial checklist or FRMI-specific clue.

## Measured comparison

| Measure | Prior repaired board run, 6e5ff86 | New, 5c7c98d |
|---|---:|---:|
| First answer from runner start | 12m32s | 9m32s |
| Full runner lifetime | 14m49s | 10m10s |
| Physical model requests | 290 | 238 |
| Astra/Sol input tokens | 7,629,487 | 4,341,123 |
| Astra/Sol cached input | 91.394% | 88.556% |
| Astra/Sol uncached input | 656,617 | 496,815 |
| Final board status | 3 done | 2 done, 1 still running |
| Linked follow-up investigations | 0 | 1 |

About 24% faster to the answer and 24% fewer uncached owner input tokens. The cache percentage fell while total and uncached input also fell. Terra/Luna are excluded from the owner cache calculation. All 7 forks retained exact native instruction/tool/input prefixes. This is one stochastic comparison combining named priorities, role guidance and note handling; it does not isolate causality.

## Mechanism observed

Astra launched one Terra-free historical review at receipt #6987 from her initial framing turn. The review took 4 model turns, inspected saved sources, returned its assessment at #9631, and current Astra consumed it. It caught a real wording problem: the reported debt figure was not established as debt minus cash. Astra adopted that correction at #10959. It also preserved agreement/disclosure dates and funding conditions. It endorsed the existing TTU/Amazon/funding scope rather than recommending a fresh broader investigation.

There were 19 continuous-Astra turns and 4 reviewer turns. Of 22 substantive attempts, 21 had recorded notes; the remaining attempt was an answer without its note, explicitly rejected at #13566. The delivered answer supplied the note and preserved the body byte-for-byte. Seven message-only responses successfully recorded header notes. No unnoted Astra message was delivered. One additional Sol tool-only explanation hit the older empty-action guard; its next plain peer report was delivered, but the formal submission path remained incomplete. The note guard proves protocol compliance, not that the model's justification is exhaustive or necessarily well judged.

Sol independently launched a linked sector-comparison investigation before Astra's review returned. It separated November11's common up-day from November12–13 divergence. Three worker consultations returned and were consumed; two formal reviewed submissions were delivered, included their original assessments in the lead's input, and were accepted. The catalyst worker sent useful ordinary findings after consuming its consultation but never called submit_task or finish_branch, leaving task660 open when the run became idle. No task was falsely auto-completed.

## Quality result: mixed, synthesis loss remains

The delivered answer retained the late-Friday FT publication qualification, non-binding LOI versus signed development agreements, funding-receipt uncertainty, earlier TTU signal and depressed starting price. It did not explicitly develop the customer-built facilities/lower construction-capital explanation.

The sector worker found November11 gains in QQQ/IREN/NBIS; Sol sent the daily comparison to Astra at #12897. The exact comparison was present in her actual answer input. Her first draft and delivered answer both omitted that nuance, retaining only negative full-window QQQ performance. Thus this particular loss was after successful communication, not caused by the new note repair. CoreWeave was listed as a possible comparison but was not selected for the price test; no CoreWeave-earnings explanation was developed. Under the user's criterion, the discovered first-day comparison was still lost during synthesis.

Correction after deeper inspection: Astra explicitly prepared the answer for both user and Sol twice. After the note rejection, the repeated preparations left two pending source batches; message_route treated them as ambiguous and fell back to target:user, dropping Sol from the scheduled recipients. This is reproduced with a scripted provider and is a regression in pending-draft continuity handling, not Astra forgetting the copy. Sol's late integrated report was independently underway and was staged by Terra; no post-answer review or addendum occurred. The delivery audit misses unused bodyless preparations. See the follow-up routing/causal/cache investigation in notes/v42-astra-review-frmi/followup.json and its findings.md artifact.

## Reliability and cleanup

586 offline tests passed, plus explicit changed-file compilation and lint/format checks. Live: 238/238 model requests completed, 293/293 tool jobs completed, no uncertain purchases, no untracked authored turns or unresolved delivery intents. The one rejected answer retains its honest failed receipt, followed by a separately delivered corrected attempt. No compaction/shadow cutover occurred.

CLI exit2 came from 3 Safari windows quarantined after redirect/ownership-settling failures. Original receipts remain unchanged. After validating the stopped process, native pool anchors, slots, recorded destinations and exclusive browser lease, operator cleanup closed only windows 8798/8800/8803 and restored the original running:3 state. This is not a clean automatic cleanup pass.19/19 discovery queries produced candidates; captures included 5 failures, 2 blocked pages and 1 unsupported PDF. Prepared remarks were not successfully captured.

## Evidence files

- frmi-answer.txt: exact delivered body with resolved citations; rejected-first-answer.txt preserves the earlier rejected attempt.
- astra-review.txt / astra-public-notes.txt: original public assessment and action notes.
- reflection-audit.json / semantic-proof.json: note coverage, review consumption, original final-input comparison and unchanged repaired body.
- board-audit.json / board-walkthrough.md: cards, consultations, reviewed handoffs and the open card.
- audit.json / delivery-audit.json / calls.json / branches.json: receipts, prefix/cache/timing verification.
- comparison.json, steering.txt, source-manifest.json (in logs), operator-cleanup.json.
- site/v41.html: v4.2 profiler export; 14,255 journal receipts, 238 requests, 1,857 spans. Original runtime SQLite unchanged by export.
