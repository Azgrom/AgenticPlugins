#!/usr/bin/env python3
"""Backlog helper for the planning-a-large-project contract, version 3.

Run it with `python3 -B` so it never writes bytecode into a backlog or repository.
Commands: init, sync, doctor, validate, resume, preflight, update, add-task, archive, query, cost.
Exit codes: 0 ok, 1 checks or preflight failed, 2 usage or environment error.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import backlog_checks as checks  # noqa: E402
import backlog_model as model  # noqa: E402
import backlog_storage as storage  # noqa: E402

TEMPLATES = SKILL / "assets" / "templates"
CONTRACT = SKILL / "references" / "contract.md"
HOOKS = SCRIPTS / "hooks"
EXECUTING_SKILL = SKILL.parent / "executing-a-large-project" / "SKILL.md"
WARN_CAP_PER_RULE = 5


def contract_sha() -> str:
    return hashlib.sha256(CONTRACT.read_bytes()).hexdigest()[:12] if CONTRACT.is_file() else "unknown"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temporary, path)


def fill(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        template = template.replace(f"<<{key}>>", value)
    return template


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def write_skeleton(backlog: Path, name: str, objective: str, storage_line: str,
                   code_line: str, baseline_line: str) -> None:
    values = {
        "NAME": name,
        "OBJECTIVE": objective,
        "STORAGE": storage_line,
        "CODE": code_line,
        "BASELINE": baseline_line,
        "CONTRACT_SHA": contract_sha(),
        "TOOL": str(SCRIPTS / "backlog.py"),
    }
    for source, target in (
        ("STATE.md", "STATE.md"),
        ("PROTOCOL.md", "PROTOCOL.md"),
        ("PLAN.md", "PLAN.md"),
        ("prep-task.md", "tasks/PREP-01.md"),
    ):
        atomic_write(backlog / target, fill(model.read_text(TEMPLATES / source), values))
    row = {
        "id": "PREP-01", "phase": "P0", "title": "Prepare the plan", "task": "tasks/PREP-01.md",
        "deps": [], "status": "in_progress", "successor": None, "checkpoint": None,
    }
    atomic_write(backlog / "tasks" / "index.json", model.dump_index([row]))
    atomic_write(backlog / ".gitignore", "__pycache__/\n*.pyc\n")


def print_report(report: checks.Report, all_warnings: bool = False, summary: bool = False) -> int:
    errors = report.errors
    warnings = [finding for finding in report.findings if finding.level != "ERROR"]
    for finding in errors:
        print(finding)
    if summary:
        if warnings:
            counts = Counter(finding.rule for finding in warnings)
            detail = ", ".join(f"{rule}={count}" for rule, count in sorted(counts.items()))
            print(f"WARN summary: {detail}")
    elif all_warnings:
        for finding in warnings:
            print(finding)
    else:
        shown: Counter[str] = Counter()
        suppressed: Counter[str] = Counter()
        for finding in warnings:
            if shown[finding.rule] < WARN_CAP_PER_RULE:
                print(finding)
                shown[finding.rule] += 1
            else:
                suppressed[finding.rule] += 1
        if suppressed:
            detail = ", ".join(f"{rule}=+{count}" for rule, count in sorted(suppressed.items()))
            print(f"WARN suppressed ({sum(suppressed.values())} more: {detail}); pass --all-warnings to list")
    print(f"validate: {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def read_state(backlog: Path) -> tuple[str, dict[str, list[str]]]:
    path = backlog / "STATE.md"
    if not path.is_file():
        raise storage.StorageError(f"{path} not found; pass the backlog root with --backlog")
    text = model.read_text(path)
    return text, model.parse_keys(text, stop_at_heading=False)


def replace_key_line(text: str, key: str, value: str) -> str:
    prefix = f"{key}:"
    lines = text.splitlines(keepends=True)
    replaced = False
    out: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].startswith(prefix) and not replaced:
            out.append(f"{key}: {value}\n")
            replaced = True
            i += 1
            while i < len(lines) and lines[i].startswith(("  ", "\t")) and lines[i].strip():
                i += 1
            continue
        out.append(lines[i])
        i += 1
    if not replaced:
        raise storage.StorageError(f"no '{prefix}' line found to replace")
    return "".join(out)


def set_or_insert_baseline(text: str, baseline_value: str) -> str:
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("baseline:"):
            lines[i] = f"baseline: {baseline_value}\n"
            return "".join(lines)
    for anchor in ("requirements:", "outcome:"):
        for i, line in enumerate(lines):
            if line.startswith(anchor):
                j = i + 1
                while j < len(lines) and lines[j].startswith(("  ", "\t")) and lines[j].strip():
                    j += 1
                lines.insert(j, f"baseline: {baseline_value}\n")
                return "".join(lines)
    lines.insert(0, f"baseline: {baseline_value}\n")
    return "".join(lines)


def cmd_init(args: argparse.Namespace) -> int:
    objective = args.objective or "record the requested outcome"
    if not storage.NAME.match(args.name):
        raise storage.StorageError(f"backlog name {args.name!r} must match {storage.NAME.pattern}")
    if args.profile == "directory":
        if not args.path:
            raise storage.StorageError("--path is required for the directory profile")
        backlog = Path(args.path).resolve()
        if backlog.exists() and any(backlog.iterdir()):
            raise storage.StorageError(f"{backlog} exists and is not empty")
        backlog.mkdir(parents=True, exist_ok=True)
        messages = [f"created directory backlog at {backlog}"]
        storage_line, code_line, baseline_line = f"directory {backlog}", "none", "none"
    else:
        if not args.code:
            raise storage.StorageError("--code <repository> is required for the orphan-worktree profile")
        code = Path(args.code).resolve()
        backlog, messages = storage.create_orphan_worktree(
            code, args.name, Path(args.path) if args.path else None, HOOKS if args.install_hooks else None
        )
        storage_line = f"orphan-worktree backlog/{args.name} at {backlog}"
        identity = storage.code_identity(code)
        code_line = storage.code_line(identity)
        baseline_line = f"{identity['sha'][:12]} ({identity['observed'][:10]})"
    write_skeleton(backlog, args.name, objective, storage_line, code_line, baseline_line)
    for message in messages:
        print(message)
    return print_report(checks.validate(backlog, TEMPLATES))


def cmd_sync(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    text, keys = read_state(backlog)
    code = args.code or model.code_path(keys)
    if not code:
        raise storage.StorageError("STATE's code: line names no code worktree; pass --code")
    identity = storage.code_identity(Path(code))
    line = "code: " + storage.code_line(identity)
    print(line)
    if args.write:
        atomic_write(backlog / "STATE.md", replace_key_line(text, "code", storage.code_line(identity)))
    if args.pin:
        ref = storage.pin(Path(code), model.backlog_name(keys), args.pin, identity["sha"])
        print(f"pinned {ref} at {identity['sha'][:12]}")
        if identity["state"] != "clean":
            print("warning: the code worktree has uncommitted changes; the pin covers committed work only",
                  file=sys.stderr)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    _, keys = read_state(backlog)
    results = storage.doctor(backlog, model.first(keys, "storage") or "", model.code_path(keys), model.backlog_name(keys))
    for level, message in results:
        print(f"{level} doctor: {message}")
    errors = sum(1 for level, _ in results if level == "ERROR")
    print(f"doctor: {errors} errors, {len(results) - errors} warnings")
    return 1 if errors else 0


def cmd_validate(args: argparse.Namespace) -> int:
    report = checks.validate(Path(args.backlog).resolve(), TEMPLATES)
    return print_report(report, all_warnings=args.all_warnings, summary=args.summary)


def _plan_requirements(backlog: Path) -> set[str]:
    path = backlog / "PLAN.md"
    if not path.is_file():
        return set()
    return set(model.table_first_column(model.read_text(path), "Requirements"))


def _protocol_invariants(backlog: Path) -> str | None:
    path = backlog / "PROTOCOL.md"
    if not path.is_file():
        return None
    keys = model.parse_keys(model.read_text(path), stop_at_heading=False)
    value = (model.first(keys, "invariants") or "").strip()
    if not value or value.lower() == "none" or (value.startswith("{") and value.endswith("}")):
        return None
    return value


def _preflight_task(backlog: Path, row: dict, by_id: dict[str, dict], requirements: set[str],
                    code_dir: Path | None) -> tuple[list[str], bool]:
    """Audit one task for unmet/unwired deps, baseline drift, stub status and missing owned parents."""
    issues: list[str] = []
    tid = row["id"]
    unmet = [f"{dep}({by_id.get(dep, {}).get('status', 'missing')})"
             for dep in row["deps"] if by_id.get(dep, {}).get("status") != "done"]
    if unmet:
        issues.append(f"unmet deps: {', '.join(unmet)}")

    task_path = backlog / str(row["task"])
    if not task_path.is_file():
        issues.append(f"task file missing: {row['task']}")
        return issues, True

    keys = model.parse_keys(model.read_text(task_path))
    known_unwired, ghosts = model.entry_task_refs(
        model.first(keys, "entry") or "", set(by_id), tid, set(row["deps"]), requirements
    )
    if known_unwired:
        issues.append(f"unwired entry deps: {', '.join(known_unwired)}")
    if ghosts:
        issues.append(f"unregistered entry tasks: {', '.join(ghosts)}")

    raw_baseline = model.first(keys, "baseline")
    bkind = model.baseline_kind(raw_baseline)
    backlog_prefixes = ("tasks/", "research/", "evidence/", "checkpoints/")
    owns_paths = [
        p for p in model.extract_literal_paths(model.first(keys, "owns") or "")
        if not p.startswith(backlog_prefixes) and not (backlog / p).exists()
    ]

    if bkind == "stub":
        issues.append("baseline: stub (expand against live code before starting)")
    elif bkind == "invalid":
        issues.append(f"baseline: invalid ({raw_baseline!r})")
    elif bkind == "missing" and code_dir and not tid.startswith("PREP-"):
        issues.append("baseline: missing (verify live code state and stamp baseline)")

    if code_dir and code_dir.is_dir() and bkind not in ("none",):
        sha = model.baseline_sha(raw_baseline) if bkind == "sha" else None
        drift = storage.code_drift(code_dir, sha, owns_paths)
        if drift["status"] == "unknown_commit":
            issues.append(f"baseline {sha}: commit not found in {code_dir}")
        elif drift["status"] == "diverged":
            issues.append(
                f"baseline {sha}: diverged (+{drift['ahead']}/-{drift['behind']} commits vs {drift['head']}, "
                f"{drift['changed_total']} files changed)"
            )
        elif drift["status"] == "stale":
            owned = drift["owned_changes"]
            if owned:
                preview = "; ".join(owned[:5]) + (f" (+{len(owned) - 5} more)" if len(owned) > 5 else "")
                issues.append(
                    f"baseline {sha}: +{drift['ahead']} commits to {drift['head']}; "
                    f"owned paths changed: {preview}"
                )
            else:
                issues.append(
                    f"baseline {sha}: +{drift['ahead']} commits to {drift['head']} "
                    f"({drift['changed_total']} files changed; verify prerequisites and invariants)"
                )
        if drift["missing_parents"]:
            issues.append(f"owns missing parent dir: {', '.join(drift['missing_parents'][:5])}")

    return issues, bool(issues)


def cmd_preflight(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    _, state = read_state(backlog)
    rows = model.load_all_index(backlog)
    for row in rows:
        invalid = model.index_row_errors(row)
        if invalid:
            raise storage.StorageError(f"invalid index fields: {', '.join(invalid)}; run validate")
    by_id = {row["id"]: row for row in rows}
    requirements = _plan_requirements(backlog)
    code_str = model.code_path(state)
    code_dir = Path(code_str) if code_str else None

    if args.all:
        targets = [row for row in rows if row["status"] != "done"]
    else:
        task_id = args.task
        if not task_id:
            match = model.CURSOR.match(model.first(state, "cursor") or "")
            if not match:
                raise storage.StorageError("STATE has no valid cursor; pass --task <ID> or --all")
            task_id = match["task"]
        if task_id not in by_id:
            raise storage.StorageError(f"no task {task_id} in index")
        targets = [by_id[task_id]]

    invariants = _protocol_invariants(backlog)
    if invariants:
        print(f"invariants: {invariants}")

    flagged = 0
    for row in targets:
        issues, has_issues = _preflight_task(backlog, row, by_id, requirements, code_dir)
        if has_issues:
            flagged += 1
            print(f"DRIFT {row['id']} ({row['status']}):")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print(f"OK    {row['id']} ({row['status']})")
    print(f"preflight: {len(targets)} checked, {flagged} need review")
    return 1 if flagged else 0


def cmd_resume(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    _, state = read_state(backlog)

    print(f"backlog: {model.first(state, 'backlog') or ''}")
    print(f"lifecycle: {model.first(state, 'lifecycle') or ''} | plan: {model.first(state, 'plan') or ''}")
    print(f"cursor: {model.first(state, 'cursor') or ''}")
    print(f"next: {model.first(state, 'next') or ''}")
    for key in ("pending", "operations"):
        val = model.first(state, key) or "none"
        if val != "none":
            print(f"{key}: {val}")
    print(f"read: {model.first(state, 'read') or ''}")

    code_str = model.code_path(state)
    code_dir = Path(code_str) if code_str else None
    if code_dir:
        if not code_dir.is_dir():
            print(f"ERROR code: worktree {code_dir} not found")
        else:
            live = storage.code_identity(code_dir)
            recorded = model.code_ref(state)
            live_short = f"{live['branch']} {live['sha'][:12]} {live['state']}"
            if not recorded or recorded["sha"] != live["sha"][:len(recorded["sha"])] or recorded["state"] != live["state"]:
                rec_short = f"{recorded['branch']} {recorded['sha']} {recorded['state']}" if recorded else "unparsed"
                print(f"code: DRIFT live={live_short} (STATE={rec_short}); run sync --write")
            else:
                print(f"code: aligned ({live_short})")

    has_error = False
    storage_val = model.first(state, "storage") or ""
    if storage_val.startswith("orphan-worktree"):
        doc_results = storage.doctor(backlog, storage_val, code_str, model.backlog_name(state))
        doc_errors = [msg for lvl, msg in doc_results if lvl == "ERROR"]
        doc_warns = [msg for lvl, msg in doc_results if lvl == "WARN"]
        if doc_errors:
            has_error = True
            for msg in doc_errors:
                print(f"ERROR doctor: {msg}")
        elif doc_warns:
            print(f"doctor: 0 errors, {len(doc_warns)} warnings")
        else:
            print("doctor: ok")

    report = checks.validate(backlog, TEMPLATES)
    if report.errors:
        has_error = True
        for finding in report.errors:
            print(finding)
    warn_count = len(report.findings) - len(report.errors)
    if warn_count:
        counts = Counter(finding.rule for finding in report.findings if finding.level != "ERROR")
        detail = ", ".join(f"{rule}={count}" for rule, count in sorted(counts.items()))
        print(f"validate: {len(report.errors)} errors, {warn_count} warnings ({detail})")
    else:
        print(f"validate: {len(report.errors)} errors, 0 warnings")

    invariants = _protocol_invariants(backlog)
    if invariants:
        print(f"invariants: {invariants}")

    rows = model.load_all_index(backlog)
    by_id = {row["id"]: row for row in rows}
    task_id = args.task
    if not task_id:
        match = model.CURSOR.match(model.first(state, "cursor") or "")
        task_id = match["task"] if match else None
    if task_id and task_id in by_id:
        row = by_id[task_id]
        issues, has_issues = _preflight_task(backlog, row, by_id, _plan_requirements(backlog), code_dir)
        if has_issues:
            print(f"preflight {task_id}: NEEDS REVIEW")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print(f"preflight {task_id}: ok")
        if row["status"] in ("done", "blocked"):
            ready = [
                r["id"] for r in rows
                if r["status"] in ("planned", "ready")
                and all(by_id.get(dep, {}).get("status") == "done" for dep in r["deps"])
            ]
            if ready:
                print(f"startable: {', '.join(ready[:8])}")
    return 1 if has_error else 0


def cmd_update(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    active_rows = model.load_index(backlog)
    archive_rows = model.load_archive(backlog)
    by_id = {row["id"]: row for row in active_rows + archive_rows}
    row = next((item for item in active_rows if item["id"] == args.task), None)
    if row is None:
        if args.task in by_id:
            raise storage.StorageError(f"task {args.task} is in {model.ARCHIVE_FILE}; cannot mutate archived task")
        raise storage.StorageError(f"no task {args.task} in tasks/index.json")

    if args.status:
        row["status"] = args.status
    if args.checkpoint is not None:
        row["checkpoint"] = None if args.checkpoint == "none" else args.checkpoint
    if args.successor is not None:
        row["successor"] = None if args.successor == "none" else args.successor
    for dep in args.add_dep or []:
        if dep not in row["deps"]:
            row["deps"].append(dep)
    for dep in args.remove_dep or []:
        if dep in row["deps"]:
            row["deps"].remove(dep)

    atomic_write(backlog / "tasks" / "index.json", model.dump_index(active_rows))

    state_text, state_keys = read_state(backlog)
    if args.refresh_baseline:
        code_str = model.code_path(state_keys)
        if not code_str:
            raise storage.StorageError("cannot --refresh-baseline: STATE's code: line is 'none'")
        identity = storage.code_identity(Path(code_str))
        task_path = backlog / str(row["task"])
        baseline_val = f"{identity['sha'][:12]} ({identity['observed'][:10]})"
        atomic_write(task_path, set_or_insert_baseline(model.read_text(task_path), baseline_val))
        print(f"baseline {row['id']}: {baseline_val}")

    state_changed = False
    if args.cursor_step:
        cursor_val = f"{row['phase']} / {row['id']} / {args.cursor_step} — {row['status']}"
        state_text = replace_key_line(state_text, "cursor", cursor_val)
        state_changed = True
    for flag, key in (
        ("lifecycle", "lifecycle"),
        ("accepted", "accepted"),
        ("recovery", "recovery"),
        ("next", "next"),
        ("read", "read"),
    ):
        value = getattr(args, flag)
        if value is not None:
            state_text = replace_key_line(state_text, key, value)
            state_changed = True
    if state_changed:
        atomic_write(backlog / "STATE.md", state_text)

    print(f"updated {row['id']} ({row['status']})")
    return 0


def cmd_add_task(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    _, state_keys = read_state(backlog)
    active_rows = model.load_index(backlog)
    all_ids = {row["id"] for row in active_rows + model.load_archive(backlog)}
    if args.id in all_ids:
        raise storage.StorageError(f"task {args.id} already exists in index")
    task_rel = f"tasks/{args.id}.md"
    task_path = backlog / task_rel
    if task_path.exists():
        raise storage.StorageError(f"{task_rel} already exists")

    deps = model.split_list(args.deps) if args.deps else []
    if args.stub:
        baseline_val = "stub"
    else:
        code_str = model.code_path(state_keys)
        if code_str and Path(code_str).is_dir():
            identity = storage.code_identity(Path(code_str))
            baseline_val = f"{identity['sha'][:12]} ({identity['observed'][:10]})"
        else:
            baseline_val = "none"

    successor_text = args.successor or "none"
    entry_text = (f"{', '.join(deps)} accepted" if deps else "entry conditions verified")
    if args.stub:
        step1 = f"- [ ] {args.id}.1 Reconcile against live code and fix exact owns/checks — done when baseline is anchored"
    else:
        step1 = f"- [ ] {args.id}.1 {{action}} — done when {{observable result}}"
    content = (
        f"# {args.id} — {args.title}\n\n"
        f"Loaded when: executing or reviewing {args.id}. Up: [STATE](../STATE.md)\n\n"
        f"outcome: {args.outcome or '{what exists when this task is done}'}\n"
        f"requirements: {args.requirements or 'none'}\n"
        f"baseline: {baseline_val}\n"
        f"entry: {entry_text}\n"
        f"owns: {args.owns or '{paths this task may change}'}\n"
        f"excludes: {{what must stay unchanged}}\n"
        f"context: {{path — the question it answers}}\n"
        f"checks: {{PROTOCOL profile}} + {{task-specific delta}}\n"
        f"exit: checkpoint checkpoints/{args.id}.md; successor {successor_text}\n\n"
        "## Steps\n\n"
        f"{step1}\n"
        f"- [ ] {args.id}.2 Review against this contract; write the checkpoint — done when validate passes\n\n"
        "## Record\n\n"
        "not started\n"
    )
    atomic_write(task_path, content)
    row = {
        "id": args.id, "phase": args.phase, "title": args.title, "task": task_rel,
        "deps": deps, "status": args.status, "successor": args.successor, "checkpoint": None,
    }
    active_rows.append(row)
    atomic_write(backlog / "tasks" / "index.json", model.dump_index(active_rows))
    print(f"added {args.id} ({task_rel}, baseline={baseline_val})")
    return 0


def cmd_archive(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    _, state = read_state(backlog)
    cursor_match = model.CURSOR.match(model.first(state, "cursor") or "")
    cursor_id = cursor_match["task"] if cursor_match else None
    active_rows = model.load_index(backlog)
    archive_rows = model.load_archive(backlog)
    before_bytes = (backlog / "tasks" / "index.json").stat().st_size

    phases = set(args.phase or [])
    keep: list[dict] = []
    moved: list[dict] = []
    for row in active_rows:
        eligible = (
            row["status"] == "done"
            and row["id"] != cursor_id
            and row.get("checkpoint") is not None
            and (args.done or row["phase"] in phases)
        )
        if eligible:
            moved.append(row)
        else:
            keep.append(row)

    if not moved:
        print("archive: 0 tasks moved")
        return 0

    atomic_write(backlog / "tasks" / "index.json", model.dump_index(keep))
    atomic_write(backlog / model.ARCHIVE_FILE, model.dump_index(archive_rows + moved))
    after_bytes = (backlog / "tasks" / "index.json").stat().st_size
    print(f"archive: moved {len(moved)} done task(s) to {model.ARCHIVE_FILE}; "
          f"tasks/index.json {before_bytes} -> {after_bytes} bytes ({len(keep)} active)")
    return 0


def row_line(row: dict) -> str:
    return f"{row['id']}  {row['status']}  {row['phase']}  {row['title']}"


def task_requirements(backlog: Path, row: dict) -> list[str]:
    path = backlog / str(row["task"])
    if not path.is_file():
        return []
    return model.split_list(model.first(model.parse_keys(model.read_text(path)), "requirements") or "")


def query_csv(path: Path, where: list[str], columns: str | None) -> int:
    fields, rows = model.read_csv(path)
    filters = []
    for condition in where:
        column, separator, value = condition.partition("=")
        if not separator or column not in fields:
            raise storage.StorageError(f"--where {condition!r}: use COLUMN=VALUE with a column of {path.name}")
        filters.append((column, value))
    chosen = model.split_list(columns) if columns else fields
    unknown = [column for column in chosen if column not in fields]
    if unknown:
        raise storage.StorageError(f"--columns: unknown {', '.join(unknown)}")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(chosen)
    for row in rows:
        if all(row.get(column) == value for column, value in filters):
            writer.writerow([row.get(column, "") for column in chosen])
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    if (backlog / "ledger.json").exists():
        from plan import compatible
        return compatible(backlog, args)
    if args.csv:
        return query_csv(backlog / args.csv, args.where or [], args.columns)
    rows = model.load_all_index(backlog)
    for row in rows:
        invalid = model.index_row_errors(row)
        if invalid:
            raise storage.StorageError(f"invalid index fields: {', '.join(invalid)}; run validate")
    by_id = {row["id"]: row for row in rows}
    if args.task:
        row = by_id.get(args.task)
        if row is None:
            print(f"no task {args.task} in tasks/index.json", file=sys.stderr)
            return 1
        print(row_line(row))
        for dep in row["deps"]:
            print(f"  dependency {dep}: {by_id.get(dep, {}).get('status', 'missing')}")
        print(f"  task file: {row['task']}")
        print(f"  checkpoint: {row['checkpoint'] or 'none'}")
        print(f"  successor: {row['successor'] or 'none'}")
        return 0
    if args.next:
        selected = [
            row for row in rows
            if row["status"] in ("planned", "ready")
            and all(by_id.get(dep, {}).get("status") == "done" for dep in row["deps"])
        ]
    elif args.status:
        selected = [row for row in rows if row["status"] == args.status]
    elif args.project:
        selected = [row for row in rows if row.get("project") == args.project]
    else:
        selected = [row for row in rows if args.requirement in task_requirements(backlog, row)]
    for row in selected:
        print(row_line(row))
    return 0


def cmd_cost(args: argparse.Namespace) -> int:
    backlog = Path(args.backlog).resolve()
    _, keys = read_state(backlog)
    candidates = [EXECUTING_SKILL, backlog / "STATE.md", backlog / "PROTOCOL.md"]
    candidates += [backlog / item for item in model.split_list(model.first(keys, "read") or "")]
    files: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved.is_file() and resolved not in files:
            files.append(resolved)
    total = 0
    for path in files:
        size = path.stat().st_size
        total += size
        print(f"{size:>8} bytes  ~{size // 4:>6} tokens  {path}")
    print(f"{total:>8} bytes  ~{total // 4:>6} tokens  resume set (steady-state; contract.md loaded on demand)")
    index_path = backlog / "tasks" / "index.json"
    if index_path.is_file():
        idx_size = index_path.stat().st_size
        active_cnt = len(model.load_index(backlog))
        arch_cnt = len(model.load_archive(backlog))
        print(f"{idx_size:>8} bytes  ~{idx_size // 4:>6} tokens  tasks/index.json ({active_cnt} active, {arch_cnt} archived)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="backlog.py", description="Backlog helper for contract version 3.")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create a backlog from the templates")
    init.add_argument("--name", required=True, help="backlog name; the branch becomes backlog/<name>")
    init.add_argument("--code", help="code repository (orphan-worktree profile)")
    init.add_argument("--path", help="backlog directory (default: <repo parent>/backlog-<name>)")
    init.add_argument("--profile", choices=("orphan-worktree", "directory"), default="orphan-worktree")
    init.add_argument("--objective", default="", help="requested outcome, written into STATE and PLAN")
    init.add_argument("--install-hooks", action="store_true", help="install the backlog-guard git hooks")

    for name, summary in (
        ("sync", "record the code worktree's identity"),
        ("doctor", "check that the backlog and code stay separated"),
        ("validate", "check the backlog against the contract"),
        ("resume", "print a compact session-boot brief (state, drift, doctor, validate, preflight)"),
        ("preflight", "audit task baseline drift, owned paths and unwired prerequisites"),
        ("update", "atomically update a task row, STATE fields, or task baseline"),
        ("add-task", "create a task file from template and append it to tasks/index.json"),
        ("archive", "move completed tasks out of tasks/index.json into tasks/archive.json"),
        ("query", "print selected index rows or bulk-table rows"),
        ("cost", "print the size of the steady-state resume set"),
    ):
        command = commands.add_parser(name, help=summary)
        command.add_argument("--backlog", default=".", help="backlog root (default: current directory)")
        if name == "sync":
            command.add_argument("--code", help="code worktree (default: from STATE's code: line)")
            command.add_argument("--write", action="store_true", help="replace STATE's code: line")
            command.add_argument("--pin", metavar="TASK", help="create refs/backlog/<name>/<TASK> at HEAD")
        elif name == "validate":
            command.add_argument("--all-warnings", action="store_true", help="print every warning without per-rule capping")
            command.add_argument("--summary", action="store_true", help="print errors in full and summarize warnings by rule")
        elif name == "resume":
            command.add_argument("--task", metavar="ID", help="task to preflight (default: STATE cursor task)")
        elif name == "preflight":
            group = command.add_mutually_exclusive_group()
            group.add_argument("--task", metavar="ID", help="check one task (default: STATE cursor task)")
            group.add_argument("--all", action="store_true", help="check every non-done task")
        elif name == "update":
            command.add_argument("--task", required=True, metavar="ID")
            command.add_argument("--status", choices=model.STATUSES)
            command.add_argument("--checkpoint", metavar="PATH|none")
            command.add_argument("--successor", metavar="ID|none")
            command.add_argument("--add-dep", action="append", metavar="ID")
            command.add_argument("--remove-dep", action="append", metavar="ID")
            command.add_argument("--cursor-step", metavar="STEP", help="update STATE cursor to this task and step")
            command.add_argument("--lifecycle", choices=model.LIFECYCLES)
            command.add_argument("--accepted")
            command.add_argument("--recovery")
            command.add_argument("--next")
            command.add_argument("--read")
            command.add_argument("--refresh-baseline", action="store_true", help="stamp current code HEAD into task baseline:")
        elif name == "add-task":
            command.add_argument("--id", required=True)
            command.add_argument("--phase", required=True)
            command.add_argument("--title", required=True)
            command.add_argument("--deps", default="", help="comma-separated dependency IDs")
            command.add_argument("--successor", default=None)
            command.add_argument("--status", choices=model.STATUSES, default="planned")
            command.add_argument("--requirements", default="")
            command.add_argument("--outcome", default="")
            command.add_argument("--owns", default="")
            command.add_argument("--stub", action="store_true", help="create a thin distant stub (baseline: stub)")
        elif name == "archive":
            group = command.add_mutually_exclusive_group(required=True)
            group.add_argument("--done", action="store_true", help="archive all accepted done tasks (except cursor)")
            group.add_argument("--phase", action="append", metavar="PHASE", help="archive done tasks in PHASE")
        elif name == "query":
            group = command.add_mutually_exclusive_group(required=True)
            group.add_argument("--task", metavar="ID")
            group.add_argument("--next", action="store_true", help="planned or ready tasks whose dependencies are done")
            group.add_argument("--status", choices=model.STATUSES)
            group.add_argument("--project")
            group.add_argument("--requirement", metavar="ID")
            group.add_argument("--csv", metavar="PATH", help="bulk table, relative to the backlog root")
            command.add_argument("--where", action="append", metavar="COLUMN=VALUE")
            command.add_argument("--columns", metavar="A,B")
    return parser


COMMANDS = {
    "init": cmd_init,
    "sync": cmd_sync,
    "doctor": cmd_doctor,
    "validate": cmd_validate,
    "resume": cmd_resume,
    "preflight": cmd_preflight,
    "update": cmd_update,
    "add-task": cmd_add_task,
    "archive": cmd_archive,
    "query": cmd_query,
    "cost": cmd_cost,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command in ("update", "add-task", "archive") or (
                args.command == "sync" and (args.write or args.pin)):
            from core.legacy import probe
            from core.storage import locked, require
            root = Path(args.backlog).resolve()
            probe(root)
            with locked(root):
                require(probe(root)["variant"] == "backlog", "writer.variant", "expected backlog v3")
                return COMMANDS[args.command](args)
        return COMMANDS[args.command](args)
    except (storage.StorageError, ValueError, OSError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
