# Concrete answer review

The current protocol replaces agreement on a general framing with review of the
actual candidate answer. It applies to fresh CLI workspaces (`--answer-review
required`, the default) when a persistent Sol has worked on the task. Existing
workspaces retain their policy; `off` is an explicit fresh-workspace comparison.

## Ordinary messages, exact revisions

Sol keeps a small Markdown findings file with consequential observations,
implications, source handles, limitations and current treatment. Material findings
from forks remain visible even when the latest narrative omits them. No fixed
schema or automatic semantic approval is imposed. Share a revision alongside a
useful normal update:

```yaml
---
target: astra
findings: work/findings.md
---
The lower purchase price and repairability are separate considerations. Warranty
coverage remains unresolved; the updated findings file preserves that limitation.
```

The header snapshots the authorized file and exposes its source handle. A local
edit alone does not publish a new revision. Astra consumes that report, then sends
the real proposed user-facing answer to the lead:

```yaml
---
target: sol-lead
findings: s123
answer_review: {action: propose}
explain_self: |
  I retained the separate price and repair implications and made the unresolved
  warranty explicit. I excluded unrelated styling differences because the user's
  stated priorities concern cost and maintainability.
---
The actual proposed answer goes here, including its citations.
```

Use the real latest findings handle and recipient. The proposal receives an
`answerN` identifier. The public note records substantive choices; an explicit
`changes` field in `answer_review` is also supported. The harness records the note
without claiming to validate its reasoning or completeness.

Sol compares the draft with the original question, findings and relevant fork work,
not only the latest summary both leads already agree on:

```yaml
---
target: astra
answer_review: {action: agree, draft: answer456}
---
The wording preserves the distinct cost and repair implications and the remaining
warranty uncertainty. The styling exclusion fits the user's stated priorities.
```

Use `revise` for concrete objections or inability to complete the review. Agreement
may concern an honest representation of uncertainty; it does not make a disputed
hypothesis true. Empty output, delivery and task completion are not review verdicts.

After consuming agreement, Astra explicitly publishes with
`send_message(recipient="user", approved_answer="answer456")`. Leave the current
final field empty and record the publication decision in the ordinary explain_self
call. The tool sends the previous final-field draft verbatim, with only routing
front matter changed. It preserves original authoring turn, exact findings,
selected evidence and Sol assessment alongside the publication turn. No prose is
supplied in tool arguments and no model rewrites the accepted text.

## Boundaries and recovery

- Only continuous Astra proposes/publishes. The chosen persistent Sol must have
  participated in that task, consume the candidate and supply its own assessment.
- Findings files can be forwarded normally to forks or other recipients. Only
  the designated lead's copy to Astra advances its authoritative findings revision;
  a worker forwarding a file cannot replace the persistent lead's record.
- New shared findings, a newer proposal or a new user instruction cannot inherit
  agreement on the old revision. Astra must consume the assessment before publishing.
  A proposal's user-instruction boundary is frozen before inference, so directions
  arriving while the candidate is being written cannot silently authorize it.
- The content-addressed candidate, not the editable Markdown view, supplies the
  publication bytes. Re-entry/restart preserves accepted message intents and never
  purchases another model response or sends the same answer again automatically.
- Research, preliminary reports and progress messages stay independent. A direct
  answer without a Sol does not require creating a reviewer. Late new evidence can
  still produce an ordinary addendum after the agreed answer.
- An idle unresolved reviewer/author gets one direct reminder per candidate state.
  Silence never approves. Remaining reviews appear in status and cause nonzero
  idle shutdown; no timer or retry loop manufactures agreement.
- Original journals/native history stay authoritative. Review content appends to
  the existing history; pinned native prefixes and owner cache affinity are retained.

The Answers profiler view separates proposals, delivered/consumed assessments and
actual user publication, including exact body comparison. Mechanical success is
not evidence of a useful review. Live evaluation must inspect whether material
omissions were noticed, the changes were justified, and final coverage improved,
alongside extra latency, tokens and protocol failures.
# Publication receipts

An approved publication retains its actual message ID in the delivery intention.
The sender's receipt checks that message's body, sender, recipient, authoring turn
and tool job against the recorded inbox delivery. An ordinary message-ID formula
is not evidence that an approved publication failed.

Recovery also recognizes older approved publications through those exact identities.
If an old failed receipt conflicts with a real delivery, a new reconciliation
receipt makes the correction visible to the author without rewriting the old record
or sending the answer again. The regression suite checks both actual delivery and
the author's delivered status, including restart and idempotent re-entry.
