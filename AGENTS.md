# Working on Bloom v4.2

Read README.md, docs/design.md and the ignored notes/current.md before substantial work.
Integrate this experiment into `cli-v4.2-experimental` on the main GitHub repository.
Keep `cli-v4.1-experimental` unchanged. The `bloom41` Python module/CLI remain
compatible names while v4.2 develops on its own branch.
The repository's default `main` branch is not this experiment's integration target.
The user-approved architecture is inbox → agent → outbound, with Terra preparing
supplemental context concurrently instead of blocking assignments. Preserve the
latest user corrections over inherited v3/v4 assumptions.

- Visible persona names are operator-configured labels; `astra`, `sol`, `terra`
  and `luna` remain stable internal role/profile IDs. Use relationship-based
  collaboration/authority guidance and explicit `{{names.role}}` variables where
  a persona name is useful. Render only trusted instruction templates, never
  source text or authored messages. A naming change appends current-name guidance
  to retained context without rewriting native prefixes, snapshots or history.
  The profiler uses recorded labels; original IDs and receipts stay inspectable.
  Keep Astra, Sol, Terra and Luna as the defaults for ordinary work and evaluations.
  The user wants configurable names for later expansion, not arbitrary renaming
  now. Use alternate labels in a live run only when explicitly requested; isolated
  offline substitution tests can exercise other names. Preserve historical tests
  as actually recorded.

- One integrator. Do not change the separate v3/v4 checkouts, their environments,
  runtime state or active native helper. Never push private repository history.
- Commit coherent features after focused verification; update README with actual
  behavior and limits. Use this project's .venv, uv and explicit changed-file
  compilation plus runtime smoke checks. Offline tests make no paid requests.
  Local experimental worktrees may share v4.1's dependency environment. Use
  `PYTHONPATH=src:lib` for checkout commands and verify the imported package path;
  do not retarget a shared editable install or recreate its environment as part
  of routine integration. Fresh independent installations use their own venv.
- For this memory/checkpoint experiment, verify the changed mechanism with focused
  offline cases and short, explicitly budgeted live continuity/revision exercises.
  Keep frozen source and purchase receipts; measure actual cache/uncached usage.
  Run a full market evaluation only when requested. Do not restart previously
  stopped runs or substitute a broad market answer for a cutover/revision check.
- Files are authoritative; indexes are rebuildable. Preserve original messages,
  model requests, responses, tool versions, outputs, receipts and uncertain effects.
  No blind replay of accepted model purchases, commands or message delivery.
- Tools are standalone Python files in each agent's directory. Tool() supplies
  narrow authenticated capabilities, not Runtime. Native schemas come from tools.
- Terra gathers context and monitors; it never owns substantive work. Sol owns its
  work and the context accompanying its outgoing messages. Only continuous Astra
  creates persistent Sol identities. Self-forks retain their owner's identity.
- Keep Terra's working notes small and separate from full audit history. Supply
  activity facts directly, retain routine activity without automatic inference, and expose bulk evidence to
  Terra by reference. Preserve native tool continuations within each request.
- Capture outgoing message content from the model's final field. send_message
  prepares sender-selected files, existing outputs and new tool results before
  atomic delivery. Delivery is independent of assignment completion.
  A single addressed final and published-source citations need no send_message call.
  Explicit same-body fan-out uses one send_message per recipient, including user
  when intended; each delivery is independent. Missing-body recovery preserves a
  matching received pending-send destinations, including single sends and split
  arrival, without carrying recipients across new user instructions or explicit
  rerouting. Freeze repair routing before effects; incompatible batches need explicit
  sends with the body. Reconcile equivalent repeat batches using frozen recipients,
  arguments and attachment payloads. Drafts remain scoped to sender and assignment.
  Audit bodyless preparations separately; delivery to one recipient never silently
  settles another recipient's preparation.
  Outgoing reply_to is the sender, distinct from its default outbound destination.
  Fresh CLI workspaces require review of the concrete answer before finalization
  when a persistent Sol has worked on the task. Ordinary progress/research messages
  remain independent. Sol shares a compact work/findings.md revision via the findings
  header, preserving material contributions and dispositions beyond its latest
  summary. Astra sends actual final-field candidate text plus substantive change
  reasons with answer_review: {action: propose}. Sol returns an explicit agree/revise
  assessment naming that answerN revision, after consuming it. Empty output and
  delivery alone are not agreement. Changed shared findings or a newer candidate
  invalidate earlier agreement; new user instructions retain task boundaries.
  Fresh policies let Sol explicitly reassess the same candidate against updated
  findings when its text still stands. Record that exact snapshot; Astra must
  consume it and the assessment before publication. Changed text needs a new
  candidate. Preserve strict legacy semantics and prepared-turn policy; explicit
  instruction sync adopts updates for future candidates only. Concurrent question
  threads use existing tasks/findings/messages, not per-claim approval contracts.
  Continuous Astra publishes through send_message approved_answer after consuming
  agreement. Publication reuses the exact earlier authored final-field body and
  frozen evidence, recording its original turn separately from publication. It
  never silently regenerates text after review. Runtime checks establish identity,
  revision and delivery, not semantic adequacy. One idle reminder is bounded;
  unresolved review remains explicit/nonzero at idle shutdown. Historical policies
  remain frozen, and late substantive corrections remain ordinary user messages.
  Agreement concerns the current answer, not completion of all inquiry. Preserve
  material exclusions with what is established, the missing link and a disposition:
  narrower support, a useful owned test, justified exclusion or named evidence block.
  Background investigation must have an actual assignment/job; backlog is deferred.
  After delivery, queue the initial purposeful review for the inquiry, retaining
  shared findings and open Sol cards in subsequent context. Further work uses the
  existing board/messages without a review-turn quota or another approval tier.
  The initial notification is idempotent per inquiry; it is not a bound on review
  or follow-up work. Explicit instruction sync adopts this behavior for future
  answers only. Never reopen historical answers merely by starting a newer runtime.
- explain_self records observations and why the selected calls serve the task, in
  enough detail for another agent to understand the turn and continue the work.
  Keep the explanation open-ended, without fixed headings or a small word limit.
  Its tools_calling entries contain explicit names and arguments and execute as
  ordinary independent jobs. Persist the payload before effects; preserve frozen
  tool definitions, role checks, per-job results/cancellation and native history.
  Never infer executable calls from prose or turn the note into semantic approval.
  Fresh CLI workspaces require substantive Astra message-only turns to include a
  public explain_self note in the YAML final header, with the actual message in
  that same response. Record policy before creating identities; preserve old
  workspaces/turns. Missing note/body repairs bypass timing; empty parking remains
  valid. Retain received pending-send preparations across tool/repair turns until
  the matching recipient delivers or an explicit redirect settles it. A new user
  task never inherits old recipients or certifies old preparations as sent.
  Executable batch requests advertise only explain_self; discovered action schemas
  stay in its scoped catalog. Preserve old frozen calling interfaces.
  New executable-batch forks retain the parent's request instruction/catalog prefix;
  append branch capability changes without granting the parent's authority. Runtime
  checks remain authoritative and inherited native input stays exact.
  Keep the complete explanation purpose/example in that native description once.
  Role profiles carry workflow guidance; tool descriptions carry argument mechanics.
  Avoid appending duplicate protocol tutorials after each workflow correction.
- Every authored peer message includes a deterministic assignment-scoped activity
  delta with actual operations, late outcomes and original child operation identities
  in the durable record. Consumed parent/peer reports relay their already-shared
  steps with the same identities and revisions; do not drop them at a drafting hop
  or echo a recipient's own operations back to it. Do not import unreceived peer
  work or cross-assignment traces. Its input view places investigation notes before bulk evidence, with direct
  research actions and material outcomes, without routine lifecycle rows, timestamps
  or capture plumbing. Preserve full authored explanations and research questions;
  never blindly trim argument JSON before its purpose. Internal reader failures
  stay visible; successful nested work and exact metadata remain retrievable.
  Derive delivery knowledge from successful receipts and deduplicate presentation
  against actual working context. Selected attachments expand relevant evidence;
  full findings and explanations remain retrievable without another model call. Keep the exact final body,
  existing access grants, private memory boundaries and independent identity lifetime.
  Transitive evidence grants do not imply inline previews. Deduplicate views only
  against evidence actually present in the current working context.
  The opt-in used-markdown trial forwards opened/referenced saved readings and
  preserves full evidence content in Markdown. Receipt-verified source-range
  coverage, not reading ID alone, controls repeated passages. Summary exposure
  never claims passage exposure. Routine audit metadata stays retrievable by ID.
  Keep discovery entries brief, private memory excluded, and new questions and
  qualifications intact. Synthetic source-line wraps use the two-token ↪ marker;
  source bytes and character-coordinate maps remain authoritative internally.
  send_message attachments.review explicitly expands selected saved readings or
  passages with their question and qualifications. attachments.references stays
  compact. A prior summary must not suppress an explicitly requested full view.
  For already-saved review evidence, prefer review: [r123] (or result_id/section
  entries) in the final message's addressing header. The existing send tool parses
  that selection and publishes the body/detail together without an explicit
  preparation call. Header review entries can only select saved readings, not tools.
  Recognize previously expanded detail only against the exact saved reading;
  inherit it with the full parent context and reset deduplication after compaction.
  Compaction and answer-continuation prefixes retain exact authored bodies and
  retrievable attachment handles. Their strict reference-only rendering overrides
  every full-reading/source/image expansion flag and shares reference tracking
  across the prefix. References alone must never count as evidence already read.
- Short s/r references are durable workspace-local names over full internal hashes.
  Never rewrite original evidence or native history merely to shorten display IDs.
- Wait locally. Wake only for material input/results or explicitly continuing
  independent work. Do not buy model calls to poll jobs or announce receipts.
  Deliver ready reports before optional cleanup. Explicit kind: answer on a
  delivered Astra answer selects a small continuation view; fresh user directions
  restore normal context. Late corrections and pending work remain deliverable.
- A completed empty response parks cleanly; never manufacture wake-ups with shell
  sleeps. Each identity has one active turn, with no global actor cap. Each fork
  has its own authorized read scope; Terra is optional for audits using saved context.
  Historical records default to having a Terra context identity. Remote
  model/browser waits release the local tool launch budget, including nested calls.
  Explicit historical self-forks return an assessment before retiring; blocked
  checks notify their parent without automatic inference replay. Continuous Astra
  is guided to consult its earlier framing while the developing answer
  can still benefit from feedback. Current Astra decides what to investigate or
  incorporate; an initial answer need not await this review.
- Guide substantial work with work/plan.md: task hierarchy, dependencies, owners,
  expected returns and results. Launch ready independent forks together and keep
  integration with the lead. Plans are files, not submission contracts. Each fork
  has private work/scratch and read-only access to its owner's filesystem memory.
  Use exact edit_file replacements for small plan changes. notify=false explicitly
  stages a successful bookkeeping result without its own wake; errors still need
  attention. An unfinished new owner/fork turn whose entire batch returns quietly
  or whose normal results are all staged gets one durable direct continuation
  unless it sent a final message or explicitly
  set explain_self.wait=true. Empty responses and explicit waits still park;
  ordinary results remain asynchronous. Wait for actual timing decisions and
  settled result receipts; never equate notification intent with a guaranteed wake.
  Preserve historical turn policies. Never infer delivery from plan text.
  Send ready final messages before optional bookkeeping. Keep normal notification
  when the result is needed to continue, and
  launch independent research with plan edits rather than waiting on bookkeeping.
- Flat investigation forks are the current default. Persistent Astra/Sol owners
  create leaf investigations and reconsider assignments as evidence develops.
  A leaf surfaces a substantial new question to its owner while continuing useful
  work; it cannot create child investigations. V4.2 permits one explicit ancestral
  checkpoint audit, whose own delegation is disabled. Preserve the recorded runtime of historical
  workspaces instead of silently changing their frozen policies or instructions.
- Operational investigation cards use create_task/task_board/consult_task/
  submit_task/update_task. The current lead actively investigates and owns board
  decisions; workers consult task-author or worker-start checkpoints and submit
  their actual final-field report with the original assessment, evidence and
  follow-up proposals. Preserve disagreement and root-request provenance. Cards
  and their revisions have owner-approved Markdown/Git views under memory/L1/board/;
  the journal remains authoritative. No full-wave join, implicit research-worker
  cap, native-prefix rewrite or report-delivery gate on preliminary messages.
  Consultation IDs accompany assessments; an omitted ID selects the latest consumed
  assessment for that card revision. Tool-only submissions retain frozen evidence
  and use the ordinary missing-final-message/draft recovery path. Validate the
  revision again before delivery; explicit preliminary sends and new user requests
  cannot silently consume a pending board submission.
  New card/proposal priorities are critical/high/normal/low, highest first, with
  normal as the default and definitions in the tool catalog/board view. Do not
  invent numeric scales or reinterpret historical scores. Old frozen tools keep
  their declared defaults; legacy scores remain labeled and ordered separately.
  An accepted card means the scoped investigation is adequate, not that its theory
  is true. New cards issue one idle-report handoff check and, if ignored, one lead
  escalation; consumed submissions with no decision get one lead check. Wait for
  real work/assessments, never auto-accept, and expose ignored checks as incomplete.
  Historical consultants are read-only, Terra-free, and cannot recursively
  launch research. Current lead authority and stale-revision checks remain explicit.
- Each agent/fork verifies its own contributions within its assigned scope. Parents
  normally reuse supported findings with their evidence, attribution and limits;
  forwarding does not reset verification. Leads integrate and reconcile; Astra
  judges original-question coverage and the final explanation. New inferences
  need support, and source reopening should address a concrete gap, conflict or
  explicit audit. Do not impose parent certification or a verified-flag contract.
- Keep analytical guidance general: answer the actual question, use judgment about
  relevant detail and implications, and make important uncertainty visible.
  Sol develops the candidate solution; Astra forms her own understanding of the
  findings, follows useful connections and implications, and works backward through
  the candidate's claims, assumptions, evidence and investigation scope. Astra can
  pursue a new angle directly or with her own fork while Sol continues; coordinate
  specific questions without treating the entire topic as reserved to its lead.
  Astra gives Sol's observations and judgments sustained attention and room to
  develop. Both contribute interpretations and useful disagreement; Sol can explain
  why a dismissed question still matters, and Astra engages with that contribution.
  Material weak links prompt investigation or a better-supported framing while work
  continues. Preserve useful context at the strength its evidence supports.
  This is ordinary collaboration, not a domain checklist, fixed report schema or
  separate certification stage.
  Build on supported work and inspect saved evidence when more understanding helps.
  Choose investigation questions and fork ownership from the task; avoid prescribed
  domain checklists or a mandatory extra analysis pass.
- Keep consequential unanswered parts of the user's question owned. A completed
  fork assignment does not settle the larger question; reconsider an unsuccessful
  approach and pursue the next useful lead. Distinguish a genuine investigative
  limit from an unexplored avenue. Evidence and user priorities determine readiness;
  efficiency guidance must not imply an unrequested delivery deadline.
  Follow explicit user directions. Otherwise give the question full effort,
  including reviewing delivered work and continuing consequential open questions.
  Sol discusses changes to the user's goal with Astra while continuing useful work;
  routine investigation remains autonomous. Avoid soft prescriptions to keep audits
  brief or to stop after one exchange. Explain review purpose and examples clearly.
  Use ordinary messages, not another approval workflow. Discovery has an explicit
  maximum (default five, selectable one through twenty), not a minimum coverage quota.
- Sol shares developing evidence, interpretations and questions with Astra while
  feedback can still shape the work. Astra engages during the investigation, and
  Sol continues independent work while awaiting useful feedback. Use ordinary
  messages/activity/evidence, with no fixed check-in quota, acknowledgement loop,
  routine approval dependency or separate mandatory post-handoff analysis pass.
  Sol foregrounds consequential details and their implications, with selected
  support and qualifications. Astra evaluates their importance and discusses them
  while work continues; a correct headline is not a substitute for an informative
  explanation. Keep default reading previews compact and retrieve saved detail
  without new inference. More context does not mean forwarding every source again.
- Sol owns decomposition and investigation forks; Astra can own complementary work.
  A drafting leaf keeps full inherited context and works on a concrete synthesis
  question while the lead continues research. Coordinate who sends the developing
  account; subsequent updates foreground changed conclusions, assumptions and
  useful questions, retaining supporting detail and qualifications. Full revised
  accounts remain useful when an integrated explanation needs review. Feedback returns to the lead.
  Keep this ordinary asynchronous collaboration, never a package approval gate.
  Review what was actually tested against the observation's scope, period and scale;
  an aggregate does not resolve every component, and a narrowly unsuccessful search
  does not exhaust a question. Coordinate existing ownership before duplicating a
  check; do not introduce an acknowledgement dependency for independent work.
- Forward completed SearchResult result_id values with their question, exact
  passages, summaries, image coverage and provenance. source_id names original
  bytes. read_result and message handoff reuse the saved reading without inference;
  another extract must address a genuine remaining gap on the original source.
  Default reading views use the saved finding and qualifications, with image
  relevance indicated. Full passages, surrounding summaries, images and provenance
  remain retrievable. Explicit read_result/read_file results keep their detail;
  compact presentation must not buy another reader or silently clip a condition.
- Model API calls have no harness concurrency-slot limit or production request quota.
  Preserve per-request deduplication, usage accounting and durable purchase intents.
  Evaluation-only request gates count physical purchases, including retries/readers,
  settle accepted work and record an incomplete paused test without asking agents
  to ration calls or finish. Historical grants remain receipts, not active controls.
- Bound stateless Luna output and sustained repetition; preserve partial streams as
  diagnostics only. A slow read gets at most one no-tool review from its own Terra,
  within fixed reader and enclosing-tool deadlines. Explicit overloads and deliberate
  reader repair have at most one new attempt, after local termination, with separate
  purchase receipts and any remote uncertainty retained. Never replay unknown transport
  failures or interrupted purchases. Do not apply reader limits to owner synthesis.
- Keep ordinary file reads, command output and message transfer free of hidden
  inference. Only explicit research tools commission readers. Published source
  IDs preserve evidence identity and recipient access; final text stays exact.
- Record tool results and peer messages in their recipient's inbox immediately.
  When that owner is idle, its Terra reviews a compact batch to choose deliver,
  or stage for its next useful turn. Terra cannot schedule pauses, dependency
  holds or future wake deadlines. New input can prompt another decision; staged
  background alone creates no timer or polling turn. Timing reviews have no research
  tools and produce internal scheduling receipts, not extra peer chatter.
  Already-recorded historical holds retain their recovery semantics.
  Invalid, empty, failed or stalled reviews fail open. Preserve accepted model
  purchase receipts; do not replay a failed controller call.
- Direct user/urgent inputs and missing-final-message repairs bypass timing review.
  For new turns, urgency requests attention and never implicitly supersedes work.
  Cancellation of unstarted effects requires an explicit recipient-scoped turn/task
  supersession from the user or authorized owner, with its reason retained.
  Prepared historical turns retain their recorded policy. Existing accepted effects
  keep their receipts and ordinary explicit cancellation/recovery semantics.
  Preserve tool-result status and required instructions in compact snapshots;
  successful attachment preparation is not successful message delivery.
  Automatic supplemental context
  preparation remains available for direct user messages, and owners can explicitly
  message their own Terra for context. Timing control does not prepare another
  sender's attachments or approve reports.
  Routine activity/plan changes do not wake monitoring. Keep instruction sender,
  recipient and the actor's assignment distinct from root-request provenance.
- Capture/reader overlap uses durable service events. Useful partial results reach
  their caller's inbox as distinct evidence becomes ready; the timing controller
  can wake it for useful independent work before the remaining tools finish. Captured sources
  are immediately available as unread references without an inference wake.
  Batch pending evidence in the consumer's next turn; do not cap useful updates
  at one or wait for final search ranking. Terra promptly flags material additions
  relative to its prior note and the outstanding question. Keep nested sender
  preparation atomic, preserve capture freshness and
  explicit refresh, and scope snapshot reuse to one owner and its forks.
- Keep native histories and 1M configured capacity. Persistent owners approve
  their private memory/compaction; Astra approves shared memory. Original history
  remains available through retrieval and forks.
  V4.2 uses Markdown L1 task definitions, private entity notes, L2 recent
  events/learning and L3 older project accounts; raw history is DRAM. A historical
  task review returns advice to the current owner, who applies the exact proposal
  after consuming its report. Preserve checkpoints and stale-revision checks.
  Working notes and ordinary messages do not require a task-review gate.
  Shadow context replacement remains opt-in; control calls never dispatch effects,
  and promotion catches up exact new history and delivery outcomes at an idle boundary.
  Tool/contract sync is explicit, idle-only and preserves custom files and frozen
  historical requests. See docs/v42-memory.md for interfaces and acceptance checks.
- Safari search uses the preserved ordinary-session native capture implementation,
  whole document text, native images and explicit coverage. Never replace it with
  generic HTTP search as a hidden shortcut. No service-generated permission prompt.
  The CLI tab mode uses six page slots across six reusable owned capture windows, with
  background navigation/DOM reads and one capture mutex per window. Fixed slot
  layout, window anchors and document leases guard ownership; external changes
  fail explicitly and remain for review. Claim a committed destination while it
  loads; capture readiness remains separate. Drain accepted state/claim receipts
  on timeout or cancellation without replaying navigation. Keep the separate versioned Tabs Helper
  and legacy window helper compatible with their frozen clients.
  A quarantined window must not disable healthy capture windows. Reset recovery
  may normalize only an HTTP origin's empty path to '/', retaining the same native
  ownership checks. Failed captures and protected-window cleanup remain explicit.
  CLI shutdown
  drains operations, closes owned idle windows and quits Safari only when no
  windows or other shared browser clients remain. Propagate job cancellation to
  browser operations, discard queued pages and await owned-page cleanup.
  Turn/job state lookups use a disposable incremental projection; retain original
  journal authority, visibility of new indexed events, rebuild invalidation and
  defensive copies. Do not make each actor replay all historical state rows per tick.
  Keep other jobs, accepted model purchases and modified user windows intact.
- Keep credentials, runtime data, transcripts and personal notes out of Git and
  packages. Do not expose tokens in output or logs. Tool isolation and API identity
  checks must be tested; directory names alone are not a security boundary.
- Keep supporting runs under logs/codex-misc and development checkpoints under
  notes. Live inference is explicitly budgeted; no gateway/service deployment is
  included in this CLI implementation.
