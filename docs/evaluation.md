# Evaluation-only request control

`run` and `chat` have no request-count allowance. Models keep immutable purchase
intents, responses, usage and failure receipts; a test does not change their
ordinary instructions, cache keys or native prefixes. Historical `budget.granted`
events remain readable but no longer admit or block ordinary execution. An old
blocked turn still requires explicit operator recovery; upgrading does not replay it.

Use the separate driver when an experiment needs a physical-request ceiling:

```sh
.venv/bin/bloom41 --root workspace-runs/experiment evaluate --calls 40
```

`Evaluation` attaches at the pre-purchase boundary. The count includes owner,
controller, nested-reader and retry purchases, including failed accepted requests.
Completed-receipt reuse is free. The first configuration records a baseline and
ceiling; opening the same evaluation cannot silently reset or increase it. The
positive admission path does not yield between its check and the durable intent.

If another request would exceed the ceiling, the caller waits without creating a
purchase intent or producing an agent-facing budget failure. The driver waits for
accepted model purchases to settle under their existing execution safeguards,
records `evaluation.paused`, then stops its waiting work and performs ordinary
tool/browser cleanup. CLI exit 3 means the evaluation is unfinished. It does not
mark an inquiry or board card complete, force a final answer, or buy a wrap-up turn.

Requests waiting for admission retain their exact inputs in `evaluation.waiting`.
Normal cancellation receipts describe stopped execution. This is not a persisted
Python continuation: a cancelled tool is not automatically replayed on resume.
Inspect the original receipts and recover deliberately. In particular, resuming
the same evaluation does not grant more calls, and accepted/uncertain purchases
are never replayed to obtain a fresh result. An explicit later ordinary `run` has
no test ceiling; choosing it is a new operator action, not automatic recovery.

For programmatic tests, attach `Evaluation(models, calls)` and wrap the complete
operation in `await evaluation.run(operation)`. Multiple clients in one workspace
can share the controller with `attach(client)`. `EvaluationPaused` is handled by
the test runner, never delivered as a normal tool result. The included cache,
reader and memory evaluators use this boundary. Test accounting stays outside the
agent context; operation deadlines, context fit and result pagination remain real.
