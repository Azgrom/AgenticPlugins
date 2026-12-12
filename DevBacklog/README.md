# DevBacklog

DevBacklog brings together three skills for planning projects, resuming their
execution, and reviewing test adequacy. Plans use a backlog: a set of files with
task contracts, evidence, checkpoints, and an explicit next action for another
session. Each task records the code commit against which it was verified, so a
later session can detect when the code has changed since the plan was written.

| Skill | Purpose |
| --- | --- |
| [planning-a-large-project](skills/planning-a-large-project/SKILL.md) | Create or revise a phased plan with contracts, code baselines, and acceptance criteria; replan when the code drifts |
| [executing-a-large-project](skills/executing-a-large-project/SKILL.md) | Resume work with `backlog.py resume`, check each task against the live code, and progress through verified tasks |
| [reviewing-and-planning-tests](skills/reviewing-and-planning-tests/SKILL.md) | Audit test evidence and plan the necessary corrections |

## Usage

After loading this package into a host that supports skills, use prompts such as:

- `Use $planning-a-large-project to plan this migration.`
- `Use $executing-a-large-project to continue the specified backlog.`
- `Use $reviewing-and-planning-tests to review this solution's tests.`

The skills are maintained in English. The planning skill provides the
[shared contract](skills/planning-a-large-project/references/contract.md),
templates, and the `backlog.py` CLI. Execution and review use these same files;
the three skills must remain together.

## Code drift and prerequisites

A task drafted weeks before execution can name paths, modules, or prerequisites
that no longer match the code. The backlog records three facts that let the CLI
detect this:

- `baseline:` in each task file: `<sha12> (<YYYY-MM-DD>)` for the commit against
  which its owned paths and prerequisites were verified, `stub` for distant work
  not yet detailed, or `none` for work independent of the code. `add-task`
  stamps the code worktree's current commit; `validate` rejects a stub task in
  any status past `planned`.
- `deps` in `tasks/index.json`: every prerequisite named in a task's `entry:`
  must also appear there. `validate` warns about references missing from `deps`
  or from the index.
- `invariants:` in `PROTOCOL.md`: repository-wide obligations, such as
  documentation or catalogues to keep current, stated once. `resume` and
  `preflight` print them.

`backlog.py preflight` compares a task's baseline with the code worktree's
`HEAD`. It reports the commits since the baseline, changed or renamed files
under `owns:`, missing parent directories, unmet or unwired dependencies, and
unexpanded stubs. The execution skill runs this check before a `planned` or
drifted task starts. When the code disagrees with the task, execution stops,
marks the task `needs_replan`, and returns to the planning skill.

## Backlog CLI

The skills operate the backlog through `backlog.py`. From the package root, run
`python3 -B skills/planning-a-large-project/scripts/backlog.py <command> --backlog <backlog>`;
each command's `--help` lists its options.

| Purpose | Commands |
| --- | --- |
| Create the backlog and check its separation from the code | `init`, `sync`, `doctor` |
| Start a session | `resume`: state, code drift, storage check, validation summary, invariants, and pre-flight of the active task in one report |
| Check tasks against the code | `preflight --task <ID>` or `preflight --all` |
| Change the task index | `add-task` (`--stub` for distant work), `update`, `archive --done` or `archive --phase <P>` |
| Inspect the backlog | `query`, `validate`, `cost` |

These commands keep the files each session loads small:

- The execution skill contains what steady-state execution needs. A session
  reads the shared contract only to author files outside the templates, resolve
  `validate` errors, replan, close out, or migrate a legacy backlog. `cost`
  reports the size of the files a session loads.
- `validate` prints every error and at most five warnings per rule;
  `--all-warnings` prints all warnings, and `--summary` counts them by rule.
  Style warnings skip `done` tasks and their checkpoints, which are immutable.
- `add-task`, `update`, and `archive` change `tasks/index.json`, so the agent
  neither reads nor edits it by hand. The index stores one task per line.
  `archive` moves accepted `done` tasks to `tasks/archive.json`; `query`,
  `validate`, and dependency checks read both files.

## Requirements and storage

The scripts use Python 3.10 or later and its standard library. Git storage
requires Git 2.42 or later to create an orphan branch in another worktree.
The `directory` profile supports projects without Git; it records no code
worktree, so `preflight` checks dependencies and stubs but not code drift. See
the [storage rules](skills/planning-a-large-project/references/storage.md)
for creation, synchronization, and recovery.

Installing protection hooks is optional and requires user authorization.
Installing the plugin does not create a backlog or install these hooks. Test
review produces a remediation plan; carrying out that plan requires the execution
skill and the human acceptance defined in the protocol.

## Structure and distribution

`DevBacklog/` is the complete package root:

```text
.codex-plugin/plugin.json
plugin.json
skills/
  planning-a-large-project/
  executing-a-large-project/
  reviewing-and-planning-tests/
scripts/validate_package.py
AGENTS.md
README.md
LICENSE
```

The technical identifier is `devbacklog`, and the display name is `DevBacklog`.
`plugin.json` contains portable metadata; `.codex-plugin/plugin.json` points to
`./skills` and presents the plugin to Codex. References, templates, scripts,
skill metadata, and tests are included in the package.

## Local validation

Run from the package root (`DevBacklog/`):

```sh
python3 -B scripts/validate_package.py
python3 -B -m unittest discover -s skills/planning-a-large-project/scripts/tests -p 'test*.py'
```

To prepare the ZIP from the root of the publishing repository:

```sh
python3 -B ci/package.py --plugin devbacklog
```

The output is `dist/devbacklog.zip`, with the package contents directly at the
archive root. Local checks cover structure, CLI behavior, and drift detection in
temporary repositories; conversational execution and host activation require
separate evaluation.

## License

[MIT](LICENSE).
