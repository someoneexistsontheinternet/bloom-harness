# Concurrent inquiry and review

The user wants curiosity to produce useful questions and actual investigation,
with several conversations progressing together. A date-specific decomposition
was an example, not the intended architecture. This local branch builds on H5's
guidance about observations that distinguish plausible accounts.

## Questions, workers and integration

A question thread carries a developing understanding, evidence, uncertainty and a
useful next check. It uses existing task cards, headings in `work/findings.md` and
ordinary messages. A question may concern a requirement, an explanation, a tradeoff
or a surprising result. There is no new thread schema, fixed number of questions
or mandatory agent for each one.

The lead incorporates returns as they arrive. Astra can question one interpretation
while Sol or its workers investigate others. A drafting or historical fork retains
its full inherited context. Feedback reopens affected conclusions and their
dependencies; unrelated supported work stays usable. The final integrated review
still checks omissions, interactions, qualifications and the exact user-facing text.

This is guidance for model judgment, not a scheduler promise that independent work
always exists. Real dependencies and useful waiting remain. The runtime continues
to allow one active turn per identity and overlapping turns across identities.

## Candidate text and findings revisions

Previously, any shared findings change invalidated the candidate itself. A supporting
check could force Astra to generate the same prose again before Sol could agree.

Fresh policies now separate these identities:

1. Astra proposes exact final-field text using a shared findings snapshot it consumed.
2. Sol explicitly assesses that candidate. When findings changed, the assessment
   supplies the updated exact snapshot and explains its effect on the answer.
3. If the text still stands, Sol can reaffirm the same candidate. If text needs to
   change, Astra writes a new candidate for review.
4. Publication requires the latest delivered findings to match the agreement's
   assessed snapshot. Astra must have consumed both. A later update requires a
   new assessment, not automatic approval or necessarily a new draft.

Concurrent shared updates cannot silently be overwritten by an assessment based on
an earlier turn. Task/user-instruction boundaries, authority, actual consumption,
exact publication bytes and idempotent delivery remain enforced. The models decide
whether a change matters; the runtime records what they actually reviewed.

Old candidates retain the old semantics. Fresh policies record `review_updates`;
explicit Astra instruction sync adopts the change for future candidates only.
Sync the collaborating roles' instructions together so Sol also receives the
updated review guidance (`tools sync --update-instructions` without an owner filter).
Prepared turns freeze their policy. The profiler includes the snapshot assessed by
each verdict, separately from the original candidate's basis.

## Historical review packets

An L1 revision review receives relevant exact delivered answer text and subsequent
user updates already known to its owner, with delivery receipts. The task's original
origin determines scope, even when the owner is now handling a different question.
A Sol cannot acquire another owner's private work this way: only exact answer text
it already consumed from Astra is included. Original source access rules still apply.

The packet appends to the inherited checkpoint; native instructions, tools and
input prefixes remain unchanged. It states that delivery proves what was sent, not
that the task is complete. Reviewers can assess coverage directly and retrieve
specific evidence when needed instead of spending turns locating the answer.

## Verification

Offline cases exercise real loop/tool delivery for reaffirmation, material-change
revision, findings arriving during drafting or assessment, stale agreement,
restart, exact publication, legacy adoption, scoped historical packets and native
prefix preservation. Existing authority, task-boundary and delivery tests remain.

The live plan is a supplied-facts nonfinancial problem followed by a fresh FRMI run
with the H5 settings. Inspect actual overlapping feedback, evidence use, answer
coverage, serial review calls, uncached owner input, browser cleanup and all
receipts. Report mechanism uptake separately from overall answer quality. One
run cannot establish a general speedup; no benchmark-specific content enters role
guidance, and no automatic additional run is used to chase a preferred result.
