# Recovery and session handoff

Read when `backlog.py resume` reports errors or `code: DRIFT`, when STATE disagrees with artifacts, after an
interruption, for a legacy backlog, or before ending a session.

## Reconcile before continuing

Start from `backlog.py resume`, `PROTOCOL.md`, the active task and its latest checkpoint. Inspect the actual
artifacts in the code worktree (`backlog.py sync` compares live HEAD and dirty hash with `STATE.md` and the
checkpoint; a commit message or branch name never proves completion). Outside git, use `PROTOCOL.md`'s
revision, checksum or receipt method. Record what is observed, unknown and contradicted. Reuse an earlier
check result only when its inputs and outputs are demonstrably unchanged; otherwise rerun it.

| Observation | Action |
| --- | --- |
| STATE and artifacts agree | Run pre-flight if `planned` or drifted; otherwise resume the named step. |
| Task `baseline:` predates code changes, `owns:` paths moved, or prerequisites are absent in live code | Do not code against stale assumptions; set `needs_replan` via `backlog.py update` and replan via `planning-a-large-project`. |
| Output exists without an accepted checkpoint | Keep the output; run missing checks and review. |
| Checkpoint newer than STATE | Validate it against artifacts, then repair index and STATE via `backlog.py update`; never redo accepted work. |
| STATE says `done` but checkpoint is missing/incomplete | Reopen review, recover or rerun checks, and write a correction checkpoint. |
| Artifacts changed after acceptance | Reopen affected checks and dependents; keep earlier immutable checkpoints. |
| Handoff disagrees with backlog | Trust artifacts and checkpoints; a handoff adds no authority. |
| Child backlog or required file missing | Recover from durable storage, or block dependent work. |
| Operation effect unknown | Inspect job/process ID, service state and outputs before waiting or retrying. |
| `validate` reports `state.contract` (legacy) | Read `contract.md`'s Legacy backlogs section; never rewrite history. |

An uncommitted workspace is not a blocker by itself: establish ownership and whether the task allows the
changes. Stop for the user only on a material conflict, missing decision or authorization boundary, recording
the blocker and release condition.

## Long operations

Before launching work that can outlive the session, record intent, inputs, output location, task/step and
repeat-safety in the task `## Record`. Once launched, record job/process ID and log path in `STATE.md`
`operations:`. At session end, record last observed status/time, completion signal and first check for the
next session. Never restart an operation with unknown effects; block dependent work if status is unobservable.

## Persist, then hand off

Follow write order: evidence → task record → checkpoint → `backlog.py update` (index and `STATE.md` last).
Run `backlog.py resume --backlog <backlog>` and confirm zero errors and that every file on `read:` exists.

A handoff message (or optional `HANDOFF.md`) states only: backlog path and branch, latest checkpoint and
whether accepted or recovery, current task/step, one next action, and pending checks/approvals/operations.
Every fact must already live in the backlog. Keep credentials out of backlogs and handoffs.
