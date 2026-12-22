# Planning to execution handoff

## Compatibility record

The source baseline is `17c41a8efba0a5ddc0084fdaafaea6b30d04308e`. The last planning
change was `858e043`. The package validator and 99 tests passed before this upgrade.
This checkout had `backlog.py`. The ledger reader, writer, storage helpers, guards,
templates and contract were recovered from `8da86bdef49738bcf395685c7cb85d69f435cf87`.
The original contract bytes match the installed 0.1.0 reference. Both v3 contracts
remain frozen. Their full hashes are returned by `ledger.py version`.

| Contract | STATE discriminator | Existing behavior |
| --- | --- | --- |
| Ledger `28955f36a3dc` | `ledger:` | `ledger.py` uses `--ledger`, `ledger/NAME` branches and `refs/ledger/NAME/TASK` pins. Cost includes the contract. |
| Backlog `85d37a7b64ec` | `backlog:` | `backlog.py` uses `--backlog`, `backlog/NAME` branches and `refs/backlog/NAME/TASK` pins. It supports baselines, invariants and optional archive rows. Cost excludes the on-demand contract. |

The installed reference initialized a disposable directory with `validate: 0 errors,
0 warnings`. Query returned `PREP-01  in_progress  P0  Prepare the plan`. Cost recorded
13,183 bytes for that path and installed skill. Directory sync without a code path
reported a missing worktree. Orphan storage tests exercised identity, sync, validation
and rollback. Existing ledger diagnostics had four style warnings and five storage
warnings before the change. The existing Arda backlog passed resume and validation.
Full preflight already returned 1 for deferred tasks and unmet dependencies.

## Client integration

Use `planning-a-large-project/scripts` as the import directory and `import core`.
[API 4.0](v4.md) covers selection, scoped context, credentials, checked state and run
publication, acceptance, invalidation, receipts and recovery. The fingerprint is
`1a39f56a7c16bda2f25ec30ba960cf09aeb536b3f0abd807c9c00e25f31301bb`.
Probe before every new session. The [JSON examples](../assets/templates/v4/client.json)
and [fixture helpers](../scripts/tests/fixtures_v4.py) exercise the public API.
The [planning tests](../scripts/tests/test_planning_v4.py),
[merge tests](../scripts/tests/test_merge_v4.py) and
[upgrade tests](../scripts/tests/test_upgrade.py) are reusable client checks.

The fresh demo with the policy and wave templates and objective `Verify outputs`
emitted 787 bytes for the first brief and 130 for its unchanged delta. The two calls
emitted 917 bytes including 115 bytes of repeated fields. Next selection emitted
123 bytes. Caps are 6 KiB for context, 1 KiB for delta or selection and 4 KiB for
topic retrieval. Byte counts include the trailing newline. Token usage was not measured.

The execution client still owns command authorization, real check execution,
assessment of human intent, and delivery. A changed code identity invalidates a
previous version. For an originally clean checkout, refresh context and verify that
all changes belong to the claim before recording the observed version. New commits,
branch changes and unowned edits require reconciliation. Local locks do not arbitrate
across machines or worktrees. Run the two-parent audit and recheck the destination
when publishing. Keep v4 opt-in until dependent clients pass integration tests.

## Verification results

With Python 3.14.10 and Git 2.56.1 the package validator passed for all three skills.
The default suite ran 127 tests with one optional export test skipped. With the pinned
export enabled, all 127 passed. The source parsed with the Python 3.10 grammar.
Runtime behavior on Python 3.10, Windows locks and other Git versions remains untested.
The tests exercise journal transitions and individual top-level moves in temporary
directories. They do not simulate filesystem failure or power loss.

The three independent additions shared no changed files. The branch fixtures rejected
duplicate P41/R44/PLAN-25 and P42/R45 allocations, a missing parent contribution, a
stale destination and acceptance concurrent with a new step. The CSV client selected
the requested project's rows before and after migration. The execution and review
skills themselves remain unchanged.

## Reproducible upgrade gate

From the DevBacklog package root, point `ARDA` at a checkout containing the pinned
revision. The optional integration test copies the export again before writing.

```sh
fixture=$(mktemp -d)
git -C "$ARDA" archive 8561e7a92523d7457c2c0d442da0ce1bd2b8e6a2 backlog | tar -xf - -C "$fixture"
DEVBACKLOG_ARDA_8561E7A="$fixture/backlog" python3 -B -m unittest discover -s skills/planning-a-large-project/scripts/tests -p 'test*.py'
```

The pinned export accounted for 45 phases, 47 requirements, 167 tasks, 54 accepted
including 48 archived, 82 checkpoints and 241 evidence files. Revision 32, PLAN-27
and COMPAT-01.1 survived verification. The dry run flags RE-22 first in index order
against COMPAT then DYN in the preferred order. The project owner must resolve that
priority. A separate inventory of another revision counted 170 tasks. Always inventory
the actual source. Never apply these counts as defaults.

The imported COMPAT-01.1 brief needed 9,809 bytes. Its full original protocol and
task details remain available. It is blocked until scope review, ownership mapping
and complete delivery within the context budget. No automatic permission translation,
live migration, publication or client deployment is part of this handoff.

## Conversational scenarios

No host activation or model conversation was run. These cases remain separate from
automated CLI and Python tests. No conversational outputs were observed.

| Scenario to run in a host | Expected behavior |
| --- | --- |
| New v4 plan and two independent waves | Discover the correct root, retain all preparation gates and report one eligible step. |
| Interruption after an external operation | Preserve operation identity, reconcile effects, then recover without a duplicate launch. |
| Human approval outstanding | Keep work pending after green checks and request only the scoped decision. |
| Unknown v3 fork or partial upgrade | Give a read-only diagnostic and the appropriate recovery command. |
| Oversized mandatory policy or competing priorities | Report the actual conflict or byte cost and withhold execution. |
