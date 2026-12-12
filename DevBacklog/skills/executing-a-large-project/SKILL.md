---
name: executing-a-large-project
description: Use when continuing a substantial project with an existing phased backlog, resuming interrupted work from STATE.md, or handing a project task to another session.
---

# Executing a large project

Advance one verified task boundary at a time with minimal context load and live-code verification.

## Start every session

1. **One-call boot**: run `python3 -B <tool> resume --backlog <backlog>`, where `<tool>` is on `PROTOCOL.md`'s
   `authority:` line (or sibling `planning-a-large-project/scripts/backlog.py`). If no backlog exists, use
   `planning-a-large-project`.
2. **Load only the active set**: read `PROTOCOL.md` and the active task on `STATE.md`'s `read:` line. Read
   `PLAN.md`, checkpoints or linked records only when the active step needs them. Slice `tasks/index.json`
   and CSVs with `backlog.py query`. Read the [contract](../planning-a-large-project/references/contract.md)
   only for non-template authoring, `validate` errors, replanning, closeout or legacy migration.
3. **Reconcile**: if `resume` reports errors, `code: DRIFT`, an interruption or artifact disagreement, read
   [recovery](references/recovery.md) before changing anything.

Analyze, build and test only in the code worktree (`STATE.md` `code:`). Write backlog files only in the
backlog directory.

## Pre-flight gate (`planned` or drifted tasks)

Before starting any `planned` task — or when `resume` / `preflight` flags `stub`, missing/stale `baseline:`,
missing `owns:` parent or unwired `entry:` deps:

1. Verify live code against `owns:`, required prerequisites (traits, modules, interfaces, predecessor outputs)
   and `PROTOCOL.md` `invariants:`.
2. **Aligned**: anchor to HEAD and start via
   `backlog.py update --backlog <backlog> --task <ID> --refresh-baseline --status in_progress --cursor-step <ID>.1`.
3. **Drifted or missing prerequisite**: stop before coding, mark `needs_replan` via `backlog.py update`, and
   replan with `planning-a-large-project`.

## Execute and close a task boundary

| Point | Required action |
| --- | --- |
| Entry | Pass pre-flight; confirm predecessor acceptance and authorization; set `in_progress` via `backlog.py update`. |
| Work | Follow steps and domain rules; check off steps and log operation IDs in `## Record`. |
| Review | Verify outputs against `outcome:`, `owns:`, `checks:`, `PROTOCOL.md` `invariants:` and successor entry. |
| Acceptance | Apply `PROTOCOL.md` stop classes, write checkpoint, update index + `STATE.md`, and run `validate`. |

At every boundary:

1. Bind check results to final outputs (checks before the last edit do not count).
2. In git, run `backlog.py sync --backlog <backlog> --write` (add `--pin <task>` at acceptance).
3. Write `checkpoints/<ID>.md` from `assets/templates/checkpoint.md`, citing PROTOCOL check profile names
   rather than copying full commands. Quote human acceptance verbatim; stop in `awaiting_acceptance` when a
   stop class requires a human.
4. **Propagate topology/invariant changes**: if this task split/renamed paths or added a repo-wide
   convention, update `PROTOCOL.md` `invariants:` and run `backlog.py preflight --all`.
5. **Write order**: evidence → task record → checkpoint → `backlog.py update` (single latest `accepted:`;
   minimal `read:`: `PROTOCOL.md, tasks/<next>.md`) → `backlog.py validate --backlog <backlog>` (0 errors).
6. At phase boundaries (or on `index.archive` warning), run `backlog.py archive --backlog <backlog> --done`.

Failed checks keep the task in `review` or `blocked`. Preserve unrelated changes. Before context runs short,
persist per [recovery](references/recovery.md). At project end, follow the contract's closeout section.
