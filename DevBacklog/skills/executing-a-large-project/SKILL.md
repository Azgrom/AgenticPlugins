---
name: executing-a-large-project
description: Use when continuing a phased project from a ledger or backlog, resuming interrupted steps, verifying task acceptance, or handing work to another session.
---

# Executing a large project

Run from this skill directory with the explicit ledger root and a unique session name.

```sh
python3 -B scripts/execute.py resume --ledger "$L" --session "$S"
```

Add `--step ID` for a specific assignment. Use `--since CONTEXT_ID` only while retaining
the same brief. After context loss request it in full. Stop on ambiguity, drift, missing
authority or overflow. Follow [recovery](references/recovery.md) after interruption.
Never migrate on resume.

## Ledger v4

1. Verify live inputs, prerequisites, scope, ownership and policy. Preferences only order
   eligible work. Honor every human stop. Return invalid assumptions to planning.
2. Run `claim`, then `start` with verified entry facts. For step writes use
   `--ledger "$L" --session "$S" --step ID --expected VERSION`. Use the latest result
   version. Pass the private token and [command fields](references/commands.md) as JSON
   on stdin with `--data -`. Never log credentials.
3. Work only inside owned outputs in the named workspace. Preserve unrelated edits.
   Keep ledger writes separate. Before launch use `record` for operation intent, then
   record job and log. Never retry unknown effects. Use `suspend` to hand off.
4. Refresh after edits. Run `check` only for authorized commands. Review final artifacts,
   invariants, regressions, delivery and successor entry with `review`. Resolve failures
   and repeat affected checks. Use `complete --step ID` then `complete --task TASK` with
   its current task version. Silence and passing tests cannot satisfy a human gate.
   Keep Git acceptance blocked until planning supports v4 pins.
5. Use `close` for reviewed consolidation of accepted work. Project closeout requires
   separate final gates, coverage and delivery review.

## Version 3

Follow the [plugin ledger protocol](../planning-a-large-project/references/ledger-v3.md)
with one writer. For `backlog:` roots this client is read-only. Use the sibling
`planning-a-large-project/scripts/backlog.py resume --backlog PATH` and read PROTOCOL
and the STATE read set. Verify baselines, prerequisites and invariants before `update`.
Use `needs_replan` on drift. Record evidence, task progress and checkpoint before
index and STATE. In Git run `sync --write` and add `--pin TASK` at acceptance. Quote
human approval verbatim or cite the applicable non-stopping policy. Run `validate`.
Follow [v3 boundaries](references/recovery.md#version-3) for recovery.
