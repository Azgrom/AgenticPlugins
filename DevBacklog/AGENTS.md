# DevBacklog: package maintenance

These guidelines apply to `DevBacklog/` and its descendants. The paths below are
relative to this package root.

## Structure and dependencies

- `plugin.json` contains portable metadata; `.codex-plugin/plugin.json` contains
  skill discovery and the Codex interface. Keep identity, version, and
  presentation consistent across both files.
- The three skills in `skills/` are distributed together.
  `planning-a-large-project` provides the contract, templates, and the
  `scripts/backlog.py` CLI with its `backlog_*.py` modules;
  `executing-a-large-project` and `reviewing-and-planning-tests` depend on them.
  Preserve the relative paths between these skills.
- The skills drive the CLI by command, flag, status, and `validate` rule name.
  When a name or its output changes, update in the same change both `SKILL.md`
  files, the contract's CLI helpers, `recovery.md`, and the templates that cite
  it.
- Keep imported skills, references, and templates in English. Changes to package
  documentation must preserve commands and skill names exactly.
- Keep distributed copies self-contained. Personal installations in
  `~/.agents/skills` or `~/.codex/skills` are not package dependencies.

## Session load

An execution session loads the execution skill, `STATE.md`, `PROTOCOL.md`, and
the files on `STATE.md`'s `read:` line; `backlog.py cost` measures this resume
set. Preserve these properties when changing the skills or the CLI:

- `executing-a-large-project/SKILL.md` contains everything steady-state
  execution needs. Sessions read the contract only to author files outside the
  templates, resolve `validate` errors, replan, close out, or migrate a legacy
  backlog. Place a rule that every session needs in the execution skill or in
  `resume` output.
- `resume` boots a session in one call: errors in full, warnings counted by
  rule. `validate` caps warnings at five per rule unless `--all-warnings` is
  given. Exempt `done` tasks and their checkpoints from new style warnings;
  accepted records are immutable.
- `add-task`, `update`, and `archive` write the index one JSON object per line.
  Code that resolves tasks or dependencies reads `tasks/index.json` and
  `tasks/archive.json` together through `load_all_index`.

## Context by change

| Change | Reading |
| --- | --- |
| Backlog contract, templates, or CLI | [Contract](skills/planning-a-large-project/references/contract.md) and [storage](skills/planning-a-large-project/references/storage.md) |
| Baselines, drift checks, or prerequisite wiring | [Planning skill](skills/planning-a-large-project/SKILL.md) ("Drift prevention", "Replanning") and [execution skill](skills/executing-a-large-project/SKILL.md) ("Pre-flight gate") |
| Execution resumption and recovery | [Execution skill](skills/executing-a-large-project/SKILL.md) and [recovery](skills/executing-a-large-project/references/recovery.md) |
| Test review and planning | [Review skill](skills/reviewing-and-planning-tests/SKILL.md) and the relevant references linked within it |
| Manifests and distribution | [README.md](README.md) and `scripts/validate_package.py` |

Skill workflows are product content. Incorporating or editing these files does
not initialize a backlog or install hooks in the publishing repository.

## Verification

Run from this package root, using Python 3.10 or later and Git 2.42 or later:

```sh
python3 -B scripts/validate_package.py
python3 -B -m unittest discover -s skills/planning-a-large-project/scripts/tests -p 'test*.py'
git diff --check
```

The validator checks structure, manifest consistency, supporting files, and local
documentation links. The tests exercise the CLI, contracts, worktrees, drift
detection, and hooks in temporary repositories. Templates contain references to
generated backlog files; the CLI tests exercise the resolution of those
references.

For CLI or check changes, also run the read-only commands against an existing
backlog when one is available:

```sh
python3 -B skills/planning-a-large-project/scripts/backlog.py resume --backlog <path>
python3 -B skills/planning-a-large-project/scripts/backlog.py preflight --all --backlog <path>
python3 -B skills/planning-a-large-project/scripts/backlog.py validate --backlog <path>
python3 -B skills/planning-a-large-project/scripts/backlog.py cost --backlog <path>
```

Temporary repositories do not reproduce the warning volume, index size, or code
drift of a long-running backlog. `init`, `sync --write`, `update`, `add-task`,
and `archive` modify the target; run them only on a copy.

These checks do not run the skills in a model or establish that the host can
discover them. When changing instructions, keep a separate record of the
conversational scenarios exercised, their outputs, and the cases not run.
