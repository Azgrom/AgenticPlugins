# Recovery and session handoff

Run examples from the execution skill directory. Use [command fields](commands.md)
for mutations. Every recovery begins with the actual ledger and artifacts. A branch,
commit message, conversation or cached result cannot prove acceptance.

## Inspect before writing

```sh
python3 -B scripts/execute.py recover --ledger "$L" --session "$S" --step "$STEP"
python3 -B scripts/execute.py evidence --ledger "$L" --step "$STEP" --run "$RUN"
```

Without mutation flags `recover` is read-only. Compare current workspace, inputs and
outputs with the latest run, checkpoint and receipt. Preserve unrelated edits. Identify
observations, contradictions and unknowns. Repeat affected checks on the final artifacts.

| Observation | Next action |
| --- | --- |
| Unknown fingerprint, ambiguous root or pending migration | Leave it untouched. Use planning's [diagnostics and migration recovery](../../planning-a-large-project/references/recovery-v4.md). Never upgrade automatically. |
| Overflow | Stop. Deliver all mandatory sections before work. Ask planning to scope the content without losing any restrictions. |
| `publication.pending` | Inspect the private journal. Use `recover --ledger "$L" --publication` only for interrupted step runs and state. Conflicting bytes prevent replay. Planning must review journals involving checkpoints, receipts or migrations. |
| Missing input, changed ownership, unowned edits or stale baseline | Stop work and replan affected contracts. Keep the original evidence. For owned Git changes under an originally clean claim refresh the brief, verify the diff and use the current version. |
| Missing proof or invalidated output | Block affected work. Recover verified bytes or open a corrective task. Invalidate incorrect proof through planning. Never modify accepted checkpoints. |
| Expired or abandoned claim | Inspect the holder, job, log and observed effects first. Explicitly release only after confirming the holder stopped. Acquire a new claim with a fresh version. |
| `api.pin_missing` | Leave the Git task open. Planning 4.0 cannot publish a checked v4 acceptance pin. Never switch to a v3 writer to bypass this gate. |

```sh
python3 -B scripts/execute.py recover --ledger "$L" --step "$STEP" --abandoned "$CLAIM_ID" --reason "$OBSERVATION"
python3 -B scripts/execute.py recover --ledger "$L" --step "$STEP" --session "$S" --expected "$VERSION" --data -
```

The first command fences the former holder. The second uses the new token and verified
`observation` to resume interrupted work. It cannot grant acceptance. Recheck outputs
before completing the step. Claims coordinate only one checkout. For separate branches
reconcile both parents with the planner's `merge-check` and recheck the destination tip
before publication. Staging, commits and branch changes stay outside the execution client.

## Operations

Before launch use `record` with the private token and these fields.

```json
{
  "intent": "Render the report once",
  "inputs": "Reviewed source revision",
  "destination": "reports/audio.md",
  "repeat": "Unsafe until effects are verified",
  "signal": "Job exited and report was verified",
  "first_check": "Inspect job status, log and output digest"
}
```

After launch use `record` with `job`, `log` and `observation`. Refresh observations
with the same identifiers. The client supplies UTC observation time. Store a safe log
reference only. If interrupted before the job ID was saved, inspect the service and
actual artifacts. An intent alone leaves effects unknown.

Never retry an operation of unknown effect. When effects are established, supply
`recover` with the token, observed facts, the exact confirmed `signal` and `effect`
set to `verified` or `no effect`. The operator must verify external facts. If the
operation is still running, wait or hand off. Do not fabricate a completion signal.

## End a session

Use `suspend` with the token and one `next` action. Verify the saved brief. Hand off
only the ledger root, branch if applicable, task and step, last run or accepted proof,
next action and pending jobs, checks or approvals. Never include credentials. Session
end, step completion, task acceptance, consolidation and project closure are distinct.

## Version 3

Keep the matching [ledger](../../planning-a-large-project/references/ledger-v3.md) or
[backlog](../../planning-a-large-project/references/contract.md) protocol. Load STATE,
PROTOCOL and required reads. Check actual code with the matching `sync` or the configured
non-Git receipt. Verify predecessor acceptance, owns, live interfaces, baseline and
invariants. With backlog v3 expand stubs before starting, use `update --refresh-baseline`
for aligned planned tasks and mark drifted work `needs_replan`. After topology changes
refresh invariants and run `preflight --all`.

Reconcile newer checkpoints before repairing the cursor. Missing or incomplete proof
requires review. Keep accepted files immutable. Save operation intent in the task
record and observations in STATE. Write evidence, task record and checkpoint before
index and STATE, then validate. In Git use the matching `sync --write` with `--pin TASK`
at acceptance. For backlog v3 use `update` and archive accepted rows at phase boundaries.
A recovery checkpoint never advances acceptance.
