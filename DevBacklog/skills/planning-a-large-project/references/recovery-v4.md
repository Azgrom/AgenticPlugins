# Recovery and explicit migration

Run commands from the planning skill directory. Use a disposable copy for rehearsal.
Stop other writers first. A local lock coordinates cooperating tools in one checkout.
Separate worktrees, historical clients, editors, external jobs and Git operations
can change files independently. Keep the private sibling directory
`.<ledger-directory>.devbacklog` with its ledger. It contains locks, claims, incomplete
publications, migration journals and rollback material. Keep it out of publication.

## Probe before writing

```sh
python3 -B scripts/ledger.py version
python3 -B scripts/ledger.py version --ledger "$L"
python3 -B scripts/ledger.py upgrade --ledger "$L" --inspect
python3 -B scripts/ledger.py upgrade --ledger "$L" --dry-run
```

The last two commands inventory v3. Inspect lists input hashes and file modes.
Dry run projects the ledger in isolation and reports counts, source identity and
review items. Resolve missing owners, contradictory priorities and unclear authority
with the project owner. An acknowledgment preserves ambiguities for explicit
replanning. It never converts prose to permission. External storage needs its own
adapter. A fingerprint, structure or version mismatch requires the original contract
and a reviewed reader. Leave the source untouched.

## Upgrade only on explicit instruction

For a reviewed migration use the exact source digest from the dry run.

```sh
python3 -B scripts/ledger.py upgrade --ledger "$L" --to 4 --review "$SOURCE"
python3 -B scripts/ledger.py upgrade --ledger "$L" --verify
python3 -B scripts/plan.py validate --ledger "$L"
```

The migration registry advances from v3 to v4. It preserves the directory or orphan
worktree and leaves `.git` in place. It inventories all regular files, rejects symlinks,
stages separately and compares source aliases, phase and requirement coverage,
task status, ordered checkboxes, acceptance, operations, pending decisions, modes and
file hashes. It rechecks the source under exclusive ownership, moves the original
top-level entries into the private backup and publishes the staged entries under a
journal. No branch, commit, pin or hook is created by upgrade. Reserve space for the
private copy, staged conversion and retained backup.

Run `--verify` before making new edits. It checks exact projection equivalence.
Later, use `plan.py validate` to audit the evolving ledger. Original bytes and relative
links remain under `history/v3/`. Access a legacy route through
`plan.py topic --ledger PATH --id '@v3-checkpoints/checkpoints/PLAN-27.md'` when the
record fits. For large records select the required section. Use `inspect --id` for
legacy task and step aliases. Review the original protocol, authorizations, baseline,
ownership, local record and ordering before a scoped replan. Imported tasks remain
disabled by their local policy. Record explicit permission, checks and literal step
ownership before enabling any task. Preserve all mandatory restrictions.

## Recover an interruption

| Diagnostic or observation | Action |
| --- | --- |
| `upgrade.pending` | Use `ledger.py upgrade --ledger PATH --resume` to finish the journal, or `--rollback` to restore v3. |
| `upgrade.stale` or `upgrade.conflict` | Preserve both trees. Compare hashes, later edits and backups. Reconcile ownership before resuming. Never replace the newer content with the preview. |
| `publication.pending` | Use `plan.py recover --ledger PATH`. A journal entry must still match its old or intended new digest. Repeated recovery is safe. |
| `claim.conflict` or expired token | Verify that the owner stopped and inspect pending operations. Use `plan.py release --ledger PATH --id STEP --data FILE` with `abandoned` set to the reported claim ID and `reason` to fence the former holder. Claim again with a fresh version. |
| `write.stale`, drift or stale acceptance | Read fresh context, compare artifacts and recheck prerequisites. Replan affected work and obtain fresh evidence. |
| Missing proof or invalidated output | Block dependents. Restore verified evidence or open a corrective task. Never promote recovery or silence to acceptance. |

Rollback also journals its moves. It preserves unrelated new top-level files and
refuses changes to managed paths. A successful rollback keeps the converted tree
privately. Do not remove the journal or backups to force a retry. Recovery does not
retry external operations. Verify the job ID, log, observed status and repeat safety.

## Integrate separate branches

Record the destination commit before resolving a merge. Use `plan.py merge-check`
with that exact SHA, the destination ref and incoming commit. It reads the merge base
and both parents, audits the candidate, detects duplicate additions and lost records,
and rechecks the destination ref. Concurrent incompatible edits to one file require
reconciliation. On a stale tip start again from the new parents. The command never
stages or commits. The publishing client must recheck the tip at publication time.
