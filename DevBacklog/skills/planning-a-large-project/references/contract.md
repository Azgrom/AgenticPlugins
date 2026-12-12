# Backlog contract — version 3

Shared schema for `planning-a-large-project`, `executing-a-large-project` and `reviewing-and-planning-tests`.
Read when authoring files outside templates, replanning, closing out, migrating a legacy backlog, or resolving
a `validate` error; steady-state execution uses `backlog.py resume` and `executing-a-large-project/SKILL.md`.
Run CLI commands as `python3 -B <skill dir>/scripts/backlog.py <command> --backlog <backlog>`.

## Files and owners

Each fact has one owner; never duplicate facts across files.

| File | Owns | Read |
| --- | --- | --- |
| `STATE.md` | Current cursor and the one next action | Through `backlog.py resume` (or first) |
| `PROTOCOL.md` | Active authority, storage, authorization, delivery, stop classes, check profiles, `invariants:`, session rules | Before acting |
| `PLAN.md` | Outcome, exclusions, current revision, requirements, phases | When selecting work or replanning |
| `tasks/index.json` | Active/open tasks (phase, deps, status, successor, checkpoint) | Via `backlog.py query` / `update` / `add-task` |
| `tasks/archive.json` | Archived accepted `done` tasks (optional, managed by `backlog.py archive`) | Via `backlog.py query` |
| `tasks/<ID>.md` | One task's contract, `baseline:`, steps and resume record | For the active task |
| `checkpoints/<ID>.md` | Review, check results and acceptance at one task boundary | Only when resuming or auditing that boundary |
| `research/`, `evidence/` | Domain records, bulk tables, logs (`research/log.md`, `research/changelog.md`), scripts | When linked by the active step |

`backlog.py init` writes `STATE.md`, `PROTOCOL.md`, `PLAN.md`, `tasks/index.json` and `tasks/PREP-01.md` from
`assets/templates/`. Create new tasks with `backlog.py add-task` (or copy `assets/templates/task.md`) and
checkpoints from `assets/templates/checkpoint.md`. Move `PLAN.md`'s phase table to `phases.md` if it nears
budget.

## STATE

`STATE.md` is a compact cursor, not a history. It holds exactly these 13 keys, once each:

| Key | Value |
| --- | --- |
| `contract` | `3 sha256:<12 hex>` of this file |
| `backlog` | `<name> — <concise one-line objective>` |
| `lifecycle` | `planning`, `ready`, `executing`, `blocked`, `complete` or `archived` |
| `storage` | `orphan-worktree backlog/<name> at <path>`, `directory <path>` or `external <where>` |
| `code` | `<path> @ <branch> <sha12> clean` (or `dirty:<hash12>`), `observed <UTC time>`; `none` outside git |
| `plan` | `revision <n>` |
| `cursor` | `<phase> / <task> / <step> — <status>`, matching the index's status |
| `accepted` | Single latest accepted checkpoint and date, or `none` (earlier checkpoints live in the index) |
| `recovery` | Latest recovery checkpoint, or `none` |
| `pending` | Active pending decision or approval with scope and source, or `none` |
| `operations` | Running operations with ID, log path and last observed status, or `none` |
| `next` | One action, with its blocker or release condition |
| `read` | Minimal comma-separated files needed for `next` (steady-state: `PROTOCOL.md, tasks/<ID>.md`) |

## Statuses and task baselines

| Status | Meaning |
| --- | --- |
| `planned` | Contract or stub exists; live code state and entry conditions not yet verified |
| `ready` | Live prerequisites, `baseline:` and entry conditions verified |
| `in_progress` | Work started; active unfinished step recorded |
| `review` | Outputs exist; checks or review incomplete |
| `awaiting_acceptance` | Review passed; human approval or delivery pending |
| `done` | Accepted checkpoint proves exit and delivery conditions |
| `blocked` | Named blocker and release condition recorded |
| `needs_replan` | Code drift, missing prerequisite or invalidated assumption requires replanning |

Every task carries `baseline:`:
- `<sha12> (<YYYY-MM-DD>)`: code commit the task's `owns:`, interfaces and prerequisites were verified against;
- `stub`: thin placeholder for distant work; cannot move past `planned` until expanded against live code;
- `none`: non-code or repository-independent task.

Every task prerequisite named in `entry:` must also be listed in `tasks/index.json` `deps`. Step IDs start
with `<task ID>.`.

## Checkpoints and acceptance

Write a checkpoint at every task boundary, even within one session. Verify actual outputs against task scope,
checks, `PROTOCOL.md` `invariants:`, regressions and successor entry conditions. Reference PROTOCOL check
profile names instead of copying full command strings. Its `acceptance:` line is one of:

- `pending`;
- `human "<verbatim user words>" (<source>, <date>)`: positive and scoped to this artifact (refusal, question,
  silence, green checks or agent review is never acceptance);
- `policy <stop class>`: a non-stopping class declared in `PROTOCOL.md`.

When multiple stop classes match, the one that stops for a human wins. Accepted checkpoints are immutable: a
correction is a new checkpoint naming the claim it supersedes.

## Write order

Evidence → task record → checkpoint → index (`backlog.py update`) → `STATE.md` last; then run `validate` and
fix every error. Before a long or externally visible operation, save intent and inputs. A recovery checkpoint
never advances the accepted frontier.

## Budgets and token discipline

- **Hard limits (target)**: `STATE.md` 2 KB (≤ 1 KB), `PROTOCOL.md` 4 KB (≤ 3 KB), `PLAN.md` 8 KB, task or
  checkpoint 4 KB (≤ 2.5 KB), line 400 chars. Boot files (`STATE.md`, `PROTOCOL.md`, `PLAN.md`) never link a
  file over 16 KB; a task linking one specifies a slice command (`backlog.py query --csv <file> --where K=V`).
- **Active vs history**: keep only active rules, profiles and `invariants:` in `PROTOCOL.md` (move closed
  authorizations/instructions to `research/log.md`), only the current revision in `PLAN.md` (older revisions
  in `research/changelog.md` or git history), and only the latest checkpoint in `STATE.md` `accepted:`.
  Archive completed rows periodically with `backlog.py archive --done`.
- **Single ownership**: write shared commands, invariants and prose once in `PROTOCOL.md` or a linked record.
- **Compact evidence**: record a check as profile/command, exit code, counts and full-log sha256; keep full
  logs only for failures. Store reproducible data as generator, seed and hash. Never store backlog copies,
  older versions or build output. Files over 1 MB require a reason in `evidence/large-files.txt`.
- **Bulk tables**: CSV. Above 20 rows, require `basis` (`script`, `read`, `executed`, `inferred`) and
  `verified_by`. State constant column values once outside the table.
- **CLI helpers**: `resume` (1-call boot), `preflight` (drift & dep audit), `update` / `add-task` / `archive`
  (index mutations), `query` (slice index/CSV), `sync`, `doctor`, `validate`, `cost`.

## Scale, changes and completion

Replanning preserves completed evidence, registers missing prerequisites in `tasks/index.json`, refreshes or
stubs drifted `planned` tasks, increments `PLAN.md` `revision:`, and writes a `replan` checkpoint. New scope
requires user authorization. Structural or convention-changing tasks update `PROTOCOL.md` `invariants:` and
run `preflight --all` to flag affected `planned` tasks.

A child backlog is recorded in its parent with path, owner, input/output contract, and waited on by accepted
checkpoint. One session at a time writes the cursor; authorized parallel work splits task ownership and
reconciles before acceptance. At closeout, verify phase/final gates and requirement coverage, move durable
decisions to their maintained homes, and write a `closeout` checkpoint. Archive by default; delete only on
explicit instruction.

## Legacy backlogs

`validate` stops with `state.contract` when `STATE.md` names another contract version. Preserve files and
history, map facts onto this contract, add only the cursor, index or checkpoint needed to resume, and record
the mapping in a checkpoint.
