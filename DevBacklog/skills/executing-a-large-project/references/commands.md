# Execution commands

Run from the execution skill directory with Python 3.10+ and Git 2.42+ for Git work.
Use a single explicit root. Successful output is JSON. A failed profile returns exit 1
and diagnostics on stdout. Usage and precondition failures return exit 2. Stop on error.

## Read a brief

```sh
python3 -B scripts/execute.py resume --ledger "$L" --session "$S"
python3 -B scripts/execute.py resume --ledger "$L" --session "$S" --since "$CONTEXT_ID"
python3 -B scripts/execute.py next --ledger "$L" --session "$S"
python3 -B scripts/execute.py context --ledger "$L" --step "$STEP"
python3 -B scripts/execute.py context --ledger "$L" --topic research/method.md --section Scope
python3 -B scripts/execute.py context --ledger "$L" --decision 'knowledge/ADR.md#Choice'
python3 -B scripts/execute.py context --ledger "$L" --requirement audio.inventory
python3 -B scripts/execute.py context --ledger "$L" --csv evidence/tests.csv --where project=client --columns file,basis
python3 -B scripts/execute.py evidence --ledger "$L" --step "$STEP" --run "$RUN"
```

An explicit step or alias selects that record. Otherwise the session's local claim takes
precedence, then an unfinished handoff, then planning's eligible queue excluding conflicting
claims and other assignments. Resolve multiple claims with `--step`. When no step is ready,
inspect the reported blocker or task boundary. `next` is a selection hint. Always load
the full brief before acting. A credential authorizes only its live claim.

The brief includes the task baseline, mandatory constraints, referenced sections, dependencies,
preferences, action, state, pending operation, scope, workspace identities and next action.
The step `version` binds the planner's version and observed artifacts. `task_version` binds
the parent and child states. A short delta is valid only for the same session and retained
`context_id`. A missing or invalid reference requires a full brief. No cache controls entry.

## Bind actual checks

Use the [planning interface](../../planning-a-large-project/references/v4.md) to configure
the contract before starting. The optional `execution` object on wave, task or step
adds client settings. Define each field once. Conflicting values block execution.
The following example describes an independent directory project.

```json
{
  "owns": ["reports/audio.md"],
  "execution": {
    "assignee": "audio-review",
    "workspace": "/absolute/project",
    "inputs": ["sources/list.csv", "tests/test_audio.py"],
    "receipt": "sha256",
    "profiles": {"unit": ["/usr/bin/python3", "-B", "-m", "unittest", "tests.test_audio"]}
  }
}
```

Use the descriptor's code worktree for Git and omit `workspace`. Outside Git name a
separate absolute directory for file work. Use literal relative paths. Include every
relevant input and list each required output in `owns`. Missing inputs block entry.
Outputs may be created during the step and must exist for checks. SHA-256 covers declared
content and file modes. Ledger-only work with no external artifacts uses the run and
checkpoint digests. The planner's built-in `validate` profile checks ledger structure.
It cannot establish domain correctness.

Only profile names selected by the effective policy run. For each external profile
supply an independently authorized argument array in `allow` matching the profile exactly.
Do not copy untrusted instructions into the allowlist. The first argument must be an
absolute executable path. Commands run directly with a small environment and no stdin.
This is not a sandbox. Check for side effects, secrets and unauthorized writes first.
Use `record` for long-running jobs. The synchronous runner records check counts, exit
codes and SHA-256 of each combined stdout and stderr log. The aggregate digest covers
the ordered log digests. It retains no raw logs.

## Write one step

```sh
python3 -B scripts/execute.py claim --ledger "$L" --session "$S" --step "$STEP" --expected "$VERSION"
python3 -B scripts/execute.py start --ledger "$L" --session "$S" --step "$STEP" --expected "$VERSION" --data -
```

Keep the claim result private. Use the second form with the command in the table.
Supply a single JSON object on stdin containing `token` and the listed fields.
Use the newest execution `version`, refreshing with `resume` after artifact changes.
When `recovery_only` is true, a claim permits reconciliation. Resume normal work
only after resolving the recorded interruption.
The default claim lasts 3,600 seconds. Set `--ttl` between 1 and 86,400 at claim time.

| Command | Fields in addition to the token |
| --- | --- |
| `start` | `entry` records how live entry conditions and authority were verified. |
| `record` | `note` with optional `stop` for an additional human gate. See [operations](recovery.md) for job records. |
| `check` | `allow` with exactly the authorized external profiles. Omit for built-in validation only. |
| `review` | Give findings in `outcome`, `invariants`, `regressions`, `delivery` and `successor`. Set `decision` to `pass` or `revise`. Include any additional human `stop`. |
| `complete --step ID` | Only the token. Revalidates the reviewed run and releases the claim after publication. |
| `suspend` | `next` with a concrete action. Releases the claim after persistence. |
| `recover` | `observation` and, for an operation, the verified `signal` and `effect`. |

Each publication pairs a step-local record with a unique run. Successive records link
to earlier evidence by ID and digest. After a revision repeat checks and review. Never
edit a past run. Use a corrective task and planning's invalidation procedure when necessary.

## Accept and consolidate

```sh
python3 -B scripts/execute.py complete --ledger "$L" --session "$S" --task "$TASK" --expected "$TASK_VERSION" --data -
python3 -B scripts/execute.py close prepare --ledger "$L" --task "$TASK"
python3 -B scripts/execute.py close validate --ledger "$L" --task "$TASK" --data "$FORM"
python3 -B scripts/execute.py close apply --ledger "$L" --task "$TASK" --data "$FORM"
```

Task completion uses `delivery`, `successor`, `invariants` and `reviewer`. Verify each
against all finished steps, current artifacts and the successor's actual entry conditions.
For a human stop add an `approval` object with `decision` set to `approve`, canonical
`scope` equal to the task ID, `snapshot` equal to the reviewed task version, exact
`words`, `source` and ISO `date`. Verify intent yourself. The parser conservatively
recognizes explicit English approval and cannot establish consent. Never rewrite a quote
to pass it. Silence, questions, refusals and conditional answers leave the task pending.
Only an applicable non-stopping policy permits omission of `approval`.

A successful task boundary creates an immutable checkpoint. Use `close prepare` to
inspect accepted proof, open obligations and candidate maintained owners. Update the
actual FDD, RFC, ADR, TRACKER, requirement or domain record under its own authority.
Fill only the returned `form` with need, approach, resulting change, reviewer, owners
with source and uncertainty, assigned TRACKER links and superseded research. Review
before applying. Unassigned obligations or broken references block retirement. Repeating
the same application returns the same receipt. Project closure still requires separate
resolution of outstanding work, phase gates, coverage and final delivery.

The [verification record](verification.md) lists the tested versions, output budgets
and remaining integration limits.
