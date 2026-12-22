# Execution integration record

## Source and scope

Execution started at `17c41a8efba0a5ddc0084fdaafaea6b30d04308e`.
The previous execution change was `858e043`. The sibling planning implementation
present at startup was recorded in `83fa3698f70e3f48be237a21e86a76d32f2ae8bb`
during integration. The execution plan was available in Arda's `backlog-data-races`
worktree at `aefd13e`. This update changes only the execution skill.

The original 3,717-byte skill and 3,311-byte recovery guide used
`backlog.py resume --backlog`, followed by protocol and task reads. They required
pre-flight on drift, ordered evidence and checkpoint writes, Git sync and pins,
immutable acceptance and operation reconciliation. The sibling [backlog contract](../../planning-a-large-project/references/contract.md)
has fingerprint `85d37a7b64ec`. Its native resume remains available, with this
execution client limited to diagnostics for that variant.

## Fresh session baseline

Measured before editing the skill with a disposable directory named `ledger`, project
`demo` and objective `Verify outputs`. The [plugin v3 contract](../../planning-a-large-project/references/ledger-v3.md)
has fingerprint `28955f36a3dc`. Its session includes the following distinct reads.

| Source | Bytes |
| --- | ---: |
| Execution skill | 3,717 |
| Plugin ledger contract | 6,698 |
| STATE | 407 |
| PROTOCOL | 943 |
| PLAN | 510 |
| Preparation task | 1,300 |
| Total | 13,575 |

Six file reads including the skill. The isolated CLI measurement used one call each
for initialization, cost, validation and doctor. Stdout measured 83, 607, 31 and 95
bytes respectively. Validation had zero errors and warnings. Doctor reported skipped
separation checks for directory storage. The backlog variant measured 7,102 bytes
with its on-demand contract excluded. Its single resume call emitted 298 bytes.
Paths affect these figures. The revised 2,665-byte skill brings the same plugin v3
fixture to 12,523 bytes.

## Automated verification

From the DevBacklog package root run the following commands.

```sh
python3 -B scripts/validate_package.py
python3 -B -m unittest discover -s skills/executing-a-large-project/scripts/tests -p 'test*.py'
python3 -B -m unittest discover -s skills/planning-a-large-project/scripts/tests -p 'test*.py'
python3 -B skills/executing-a-large-project/scripts/tests/measure.py
git diff --check
```

The package validator, 32 execution tests and whitespace check passed. The planning
suite ran 127 tests with one optional export skipped. All 127 passed with the pinned
Arda export enabled as described in the [planning handoff](../../planning-a-large-project/references/handoff-v4.md).
Runtime was Python 3.14.10 and Git 2.56.1 on Linux. Python 3.10 grammar was checked
separately. Other runtimes, Windows locks, hardware failure and host activation
were not tested.

The [fixture suite](../scripts/tests/support.py) uses the packaged planner. Tests
exercise ambiguous and foreign roots, interrupted upgrades, oversized policy,
artifact drift, suspended operations, failed checks, explicit abandonment and human
stops. Concurrent local sessions and separate Git worktrees produced no shared
tracked writes for disjoint steps. Same-step and overlapping claims were refused.
Interruptions before the journal, after the journal, run and state writes, and before
claim release preserved existing outcomes. Recovery refused a checkpoint journal.
A task with changed children or a changed output could not be accepted.

Read-only checks of Arda `0ce1eae` passed resume, validation and cost. The existing
`preflight --all` failure remained with 110 of 115 tasks requiring review. No live
ledger was written.

### Context cost

The [disk benchmark](../scripts/tests/measure.py) constructs disposable trees with
a real sealed task using planning's v3 projection. It validates each tree and invokes
the CLI in separate processes. Each output took one call and included its newline.
The delta repeated 111 bytes of fields. No archived marker appeared. These are
emitted byte budgets. Selection time can grow with the open queue. Tokens were
unavailable.

| Fixture | Resume | Unchanged delta | Next |
| --- | ---: | ---: | ---: |
| 10 waves and 100 archived steps | 1,392 | 126 | 262 |
| 1,000 waves and 100,000 archived steps | 1,392 | 126 | 262 |
| Cap | 6,144 | 1,024 | 1,024 |

Topic retrieval targets 2,048 bytes and stops above 4,096. Full briefs target
3,072 bytes and short views target 512. Overflow blocks work.

## Planning maintainer handoff

The client imports `core` from the sibling `planning-a-large-project/scripts`.
It pins API 4.0 and schema SHA-256
`1a39f56a7c16bda2f25ec30ba960cf09aeb536b3f0abd807c9c00e25f31301bb`.
The [binding](../scripts/bridge.py) uses packaged core helpers for claim inspection,
scoped proof, live ownership and locked step-only replay. Keep these interfaces
available or expose equivalent public operations.

- Git acceptance remains blocked with `api.pin_missing`. The API has no v4
  checked sync and acceptance-pin operation bound to the parent version, current
  code identity and checkpoint journal. Legacy pins cannot provide this contract.
- Top-level suspended, pending and review states prevent further core claims or
  checked writes. The execution client stores its phase and operation within the
  step's `in_progress` state. It derives task review and `awaiting_acceptance`
  from finished children. Use this client throughout a task. A generic writer
  cannot interpret these execution-specific stops. Native blocked or suspended
  records still require planning reconciliation.
- Git ownership checks reject unowned dirt, including another session's concurrent
  code edits. Coordinate shared code changes independently. Local claims cannot
  arbitrate between worktrees. The two-parent merge check remains necessary.
- Non-Git receipts verify declared paths at transition time. External files can
  change outside the ledger lock. Reconcile changes and invalidate affected proof.
  Command permissions, semantic review, actual delivery and human intent require
  an accountable operator. No deployment or live upgrade was attempted.

## Conversational scenarios

These were manual walkthroughs using the packaged CLI in disposable directories,
separate from unit tests. The responses below describe the operator's handoff.
No independent model conversation or plugin discovery was exercised.

| Prompt | Observed output and response |
| --- | --- |
| “Start the next authorized step.” | With the template policy, one call emitted 1,258 bytes and selected `prep/prepare/baseline`. Verify authority and claim before work. The unchanged delta was 130 bytes and next selection was 266. |
| “Continue the interrupted inventory.” | A simulated running job 42 was recorded and suspended. A new session returned a 1,870-byte brief with `eligible=false`, `recovery_only=true`, job, log and first check. Inspect the existing job before any retry. No real external service was launched. |
| “All checks passed. Can we finish?” | All five preparation checks exited zero. Resume reported `awaiting_acceptance`. Task completion without approval returned the same diagnostic and left the checkpoint absent. Request the scoped human decision. |
