---
name: planning-a-large-project
description: Use when a substantial project needs a researched, phased plan that can survive multiple sessions, when an existing project backlog needs replanning after requirements, code topology or prerequisites change, when an existing backlog must move out of a code branch, or for explicit ledger v4 planning, consolidation and migration.
---

# Planning a large project

Prepare or realign a backlog that another session can execute without conversation history. Planning fixes
evidence, task boundaries, prerequisites and sequence; execution follows `executing-a-large-project`.

## Select the contract first

Use the packaged scripts in this skill. For an existing root run
`python3 -B scripts/ledger.py version --ledger PATH`. Stop on a mismatch, ambiguous root or
unfinished publication. Follow [recovery](references/recovery-v4.md). Never infer the writer
from a branch name, a cursor or the major version alone.

- **Backlog v3** uses the default workflow below. Keep new work here while the execution
  and review clients still depend on v3.
- **Ledger v3** uses [the original ledger contract](references/ledger-v3.md) and
  `ledger.py` with `--ledger`. Preserve its authority, evidence and storage.
- **Ledger v4** requires an explicit request for creation or upgrade. Follow the
  [v4 planner and API](references/v4.md). Use `plan.py next`, then `context --id STEP`.
  Verify authorization and all preparation gates below. Record requirements within the
  owning wave, create each parent with its first child, and expand stubs only after live
  verification. Check `impact` before a scoped replan and `validate` after publication.
  Stop on a missing prerequisite, oversized mandatory brief or pending human decision.
  Give execution the exact root, API version and selected step only when its client
  supports that version. Never synthesize a v3 cursor for v4.

For an explicit upgrade use the [migration procedure](references/recovery-v4.md).
Preserve the user's scope and unresolved decisions. A dry run grants no authorization.

## Start or resume a backlog v3 project

1. **Existing backlog**: run `python3 -B <skill dir>/scripts/backlog.py resume --backlog <backlog>` (and
   `preflight --all` when replanning) to see state, live code drift and unwired dependencies. Preserve
   completed progress and checkpoints. Read [contract](references/contract.md) when creating files outside
   templates, migrating a legacy backlog, or resolving `validate` errors.
2. **New backlog**: read [storage](references/storage.md) and initialize on an orphan branch:
   `python3 -B <skill dir>/scripts/backlog.py init --name <name> --code <repo> --objective "<outcome>"`
   (or `--profile directory --path <dir>` outside git). Ask the user before passing `--install-hooks`.
3. Record requested outcome, exclusions, active authorization, check profiles and repo-wide `invariants:` in
   `PROTOCOL.md`. Ask only about decisions that change scope or correctness; record assumptions and blockers.

Analyze, build and test code only in the code worktree. Write backlog files only in the backlog directory.

## Preparation gates (`PREP-01`)

`init` creates `tasks/PREP-01.md` with one step per gate; work through it like any other task.

| Gate | Complete when |
| --- | --- |
| Baseline | Live code state, environment, dependencies and baseline checks are recorded; inherited failures are separate. |
| Study | Correctness-sensitive requirements have authoritative sources; conflicts and unavailable evidence have stated consequences. |
| Design | Reuse candidates have dispositions; outputs, owners, interfaces, repo-wide `invariants:` and acceptance methods are fixed. |
| Decompose | Every actionable task is anchored to live code via `add-task`; distant work is a stub or expansion gate; every prerequisite is wired in `deps`. |
| Readiness | The first task can start (`preflight` clean), distant uncertainty is gated, and `STATE.md` alone leads a fresh session to it. |

For domain-governed work, read [specialization](references/specialization.md).

## Drift prevention and token discipline

- **Just-in-time detailing**: detail only the next executable slice with `baseline: <sha12> (<date>)`,
  verified `owns:` paths and concrete `checks:`. Create distant work with `backlog.py add-task --stub`
  (`baseline: stub`) or as an expansion task so volatile file paths are never pre-baked weeks ahead.
- **Zero ghost dependencies**: every task prerequisite mentioned in `entry:` must exist as a row in
  `tasks/index.json` and appear in `deps`. Register prerequisite tasks (even as `planned`, code unauthorized)
  before wiring downstream tasks.
- **Single-home `invariants:` and active-only hot files**: put repo-wide obligations (docs, catalogues,
  target matrices, formatting) once in `PROTOCOL.md` `invariants:`. Keep `PROTOCOL.md` active-only (move
  closed authorizations/instructions to `research/log.md`) and `PLAN.md` current-revision-only (older
  revisions belong in `research/changelog.md` or git history).
- **Bulk facts**: CSV tables over 20 rows carry `basis` (`script`, `read`, `executed`, `inferred`) and
  `verified_by`. Treat `inferred` values as hypotheses to verify before editing.
- **CLI index mutations**: use `backlog.py add-task`, `update` and `archive --done` instead of reading or
  hand-editing `tasks/index.json`.

## Replanning after code evolution

When code topology, interfaces, invariants or prerequisites change while tasks sit in `planned`:

1. Run `backlog.py sync --backlog <backlog> --write` and `backlog.py preflight --backlog <backlog> --all`.
2. Inspect live code for every flagged task: verify whether required traits, modules, crates and predecessor
   outputs actually exist.
3. Register any missing prerequisites with `backlog.py add-task` and wire `deps` via `backlog.py update`.
4. Update affected `owns:`, `checks:` and `PROTOCOL.md` `invariants:`; stamp live `baseline:` with
   `backlog.py update --task <ID> --refresh-baseline` (or convert distant tasks to `baseline: stub`).
5. Increment `PLAN.md` `revision:`, write a `replan` checkpoint, update `STATE.md` via `backlog.py update`,
   and run `validate`.

## Finish planning

1. Run `backlog.py validate --backlog <backlog>` and `backlog.py preflight --backlog <backlog>` until clean.
2. Confirm `STATE.md` holds one `next:` action, one latest `accepted:` checkpoint, and a minimal `read:` list
   (`PROTOCOL.md` plus the active task file only).
3. Write the planning or replan checkpoint, update the index and `STATE.md` via `backlog.py update`
   (lifecycle `ready`), and run `validate` again.
4. If execution was also requested, continue with `executing-a-large-project`; otherwise report the backlog
   path and its next action.
