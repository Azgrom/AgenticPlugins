#!/usr/bin/env python3
"""Ledger helper for the planning-a-large-project contract, versions 3 and 4.

Run it with `python3 -B` so it never writes bytecode into a ledger or repository.
Commands: init, sync, doctor, validate, query, cost, version, upgrade.
Exit codes: 0 ok, 1 checks failed, 2 usage or environment error.
"""
from __future__ import annotations

import argparse
import csv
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

import backlog_storage
import ledger_checks as checks  # noqa: E402
import ledger_model as model  # noqa: E402
import ledger_storage as storage  # noqa: E402

TEMPLATES = SKILL / "assets" / "templates" / "ledger-v3"
CONTRACT = SKILL / "references" / "ledger-v3.md"
HOOKS = SCRIPTS / "ledger_hooks"
EXECUTING_SKILL = SKILL.parent / "executing-a-large-project" / "SKILL.md"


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


def write_skeleton(ledger: Path, name: str, objective: str, storage_line: str, code_line: str) -> None:
    values = {
        "NAME": name,
        "OBJECTIVE": objective,
        "STORAGE": storage_line,
        "CODE": code_line,
        "CONTRACT_SHA": contract_sha(),
        "TOOL": str(SCRIPTS / "ledger.py"),
    }
    for source, target in (
        ("STATE.md", "STATE.md"),
        ("PROTOCOL.md", "PROTOCOL.md"),
        ("PLAN.md", "PLAN.md"),
        ("prep-task.md", "tasks/PREP-01.md"),
    ):
        atomic_write(ledger / target, fill(model.read_text(TEMPLATES / source), values))
    row = {
        "id": "PREP-01", "phase": "P0", "title": "Prepare the plan", "task": "tasks/PREP-01.md",
        "deps": [], "status": "in_progress", "successor": None, "checkpoint": None,
    }
    atomic_write(ledger / "tasks" / "index.json", json.dumps([row], indent=2) + "\n")
    atomic_write(ledger / ".gitignore", "__pycache__/\n*.pyc\n")


def print_report(report: checks.Report) -> int:
    for finding in report.findings:
        print(finding)
    errors = len(report.errors)
    print(f"validate: {errors} errors, {len(report.findings) - errors} warnings")
    return 1 if errors else 0


def read_state(ledger: Path) -> tuple[str, dict[str, list[str]]]:
    path = ledger / "STATE.md"
    if not path.is_file():
        raise storage.StorageError(f"{path} not found; pass the ledger root with --ledger")
    text = model.read_text(path)
    return text, model.parse_keys(text, stop_at_heading=False)


def cmd_init(args: argparse.Namespace) -> int:
    objective = args.objective or "record the requested outcome"
    if not storage.NAME.match(args.name):
        raise storage.StorageError(f"ledger name {args.name!r} must match {storage.NAME.pattern}")
    if args.profile == "directory":
        if not args.path:
            raise storage.StorageError("--path is required for the directory profile")
        ledger = Path(args.path).resolve()
        if ledger.exists() and any(ledger.iterdir()):
            raise storage.StorageError(f"{ledger} exists and is not empty")
        ledger.mkdir(parents=True, exist_ok=True)
        messages = [f"created directory ledger at {ledger}"]
        storage_line, code_line = f"directory {ledger}", "none"
    else:
        if not args.code:
            raise storage.StorageError("--code <repository> is required for the orphan-worktree profile")
        code = Path(args.code).resolve()
        ledger, messages = storage.create_orphan_worktree(
            code, args.name, Path(args.path) if args.path else None, HOOKS if args.install_hooks else None
        )
        storage_line = f"orphan-worktree ledger/{args.name} at {ledger}"
        code_line = storage.code_line(storage.code_identity(code))
    write_skeleton(ledger, args.name, objective, storage_line, code_line)
    for message in messages:
        print(message)
    return print_report(checks.validate(ledger, TEMPLATES))


def cmd_sync(args: argparse.Namespace) -> int:
    ledger = Path(args.ledger).resolve()
    text, keys = read_state(ledger)
    code = args.code or model.code_path(keys)
    if not code:
        raise storage.StorageError("STATE's code: line names no code worktree; pass --code")
    identity = storage.code_identity(Path(code))
    line = "code: " + storage.code_line(identity)
    print(line)
    if args.write:
        lines = text.splitlines(keepends=True)
        if not any(entry.startswith("code:") for entry in lines):
            raise storage.StorageError("STATE.md has no 'code:' line to replace")
        updated = "".join(line + "\n" if entry.startswith("code:") else entry for entry in lines)
        atomic_write(ledger / "STATE.md", updated)
    if args.pin:
        ref = storage.pin(Path(code), model.ledger_name(keys), args.pin, identity["sha"])
        print(f"pinned {ref} at {identity['sha'][:12]}")
        if identity["state"] != "clean":
            print("warning: the code worktree has uncommitted changes; the pin covers committed work only",
                  file=sys.stderr)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    ledger = Path(args.ledger).resolve()
    _, keys = read_state(ledger)
    results = storage.doctor(ledger, model.first(keys, "storage") or "", model.code_path(keys), model.ledger_name(keys))
    for level, message in results:
        print(f"{level} doctor: {message}")
    errors = sum(1 for level, _ in results if level == "ERROR")
    print(f"doctor: {errors} errors, {len(results) - errors} warnings")
    return 1 if errors else 0


def cmd_validate(args: argparse.Namespace) -> int:
    return print_report(checks.validate(Path(args.ledger).resolve(), TEMPLATES))


def row_line(row: dict) -> str:
    return f"{row['id']}  {row['status']}  {row['phase']}  {row['title']}"


def task_requirements(ledger: Path, row: dict) -> list[str]:
    path = ledger / str(row["task"])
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
    ledger = Path(args.ledger).resolve()
    if args.csv:
        return query_csv(ledger / args.csv, args.where or [], args.columns)
    rows = model.load_index(ledger)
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
        selected = [row for row in rows if args.requirement in task_requirements(ledger, row)]
    for row in selected:
        print(row_line(row))
    return 0


def cmd_cost(args: argparse.Namespace) -> int:
    ledger = Path(args.ledger).resolve()
    _, keys = read_state(ledger)
    candidates = [EXECUTING_SKILL, CONTRACT, ledger / "STATE.md", ledger / "PROTOCOL.md"]
    candidates += [ledger / item for item in model.split_list(model.first(keys, "read") or "")]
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
    print(f"{total:>8} bytes  ~{total // 4:>6} tokens  resume set")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ledger.py", description="Ledger compatibility and explicit migration.")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create a ledger from the templates")
    init.add_argument("--name", required=True, help="ledger name; the branch becomes ledger/<name>")
    init.add_argument("--code", help="code repository (orphan-worktree profile)")
    init.add_argument("--path", "--ledger", help="ledger directory (default: <repo parent>/ledger-<name>)")
    init.add_argument("--profile", choices=("orphan-worktree", "directory"), default="orphan-worktree")
    init.add_argument("--objective", default="", help="requested outcome, written into STATE and PLAN")
    init.add_argument("--install-hooks", action="store_true", help="install the ledger-guard git hooks")

    for name, summary in (
        ("sync", "record the code worktree's identity"),
        ("doctor", "check that the ledger and code stay separated"),
        ("validate", "check the ledger against the contract"),
        ("query", "print selected index rows or bulk-table rows"),
        ("cost", "print the size of the resume set"),
    ):
        command = commands.add_parser(name, help=summary)
        command.add_argument("--ledger", default=".", help="ledger root (default: current directory)")
        if name == "sync":
            command.add_argument("--code", help="code worktree (default: from STATE's code: line)")
            command.add_argument("--write", action="store_true", help="replace STATE's code: line")
            command.add_argument("--pin", metavar="TASK", help="create refs/ledger/<name>/<TASK> at HEAD")
        if name == "query":
            group = command.add_mutually_exclusive_group(required=True)
            group.add_argument("--task", metavar="ID")
            group.add_argument("--next", action="store_true", help="planned or ready tasks whose dependencies are done")
            group.add_argument("--status", choices=model.STATUSES)
            group.add_argument("--project")
            group.add_argument("--requirement", metavar="ID")
            group.add_argument("--csv", metavar="PATH", help="bulk table, relative to the ledger root")
            command.add_argument("--where", action="append", metavar="COLUMN=VALUE")
            command.add_argument("--columns", metavar="A,B")
    version = commands.add_parser("version", help="print API versions or probe an explicit ledger")
    version.add_argument("--ledger")
    upgrade = commands.add_parser("upgrade", help="inventory, preview or explicitly migrate a v3 ledger")
    upgrade.add_argument("--ledger", required=True)
    group = upgrade.add_mutually_exclusive_group()
    for action in ("inspect", "dry-run", "verify", "resume", "rollback"):
        group.add_argument("--" + action, action="store_true")
    upgrade.add_argument("--to", type=int, choices=[4])
    upgrade.add_argument("--review", help="reviewed source digest from dry run")
    return parser


COMMANDS = {
    "init": cmd_init,
    "sync": cmd_sync,
    "doctor": cmd_doctor,
    "validate": cmd_validate,
    "query": cmd_query,
    "cost": cmd_cost,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from core.legacy import probe, versions
        from core.storage import locked, require
        if args.command == "init":
            return cmd_init(args)
        root = Path(args.ledger).resolve() if args.ledger else None
        if args.command == "version":
            print(json.dumps(probe(root) if root else versions(), sort_keys=True))
            return 0
        if args.command == "upgrade":
            from core.upgrade import upgrade
            print(json.dumps(upgrade(root, **{k: v for k, v in vars(args).items()
                                             if k not in ("command", "ledger")}), sort_keys=True))
            return 0
        if args.command == "sync" and (args.write or args.pin):
            probe(root)
            with locked(root):
                info = probe(root)
                require(info["variant"] == "ledger" and info["version"] == 3,
                        "writer.variant", "sync writes require plugin v3")
                return cmd_sync(args)
        info = probe(root)
        if info["version"] == 4:
            from plan import compatible
            return compatible(root, args)
        if info["variant"] == "backlog":
            import backlog
            args.backlog = str(root)
            args.summary = args.all_warnings = False
            return backlog.COMMANDS[args.command](args)
        return COMMANDS[args.command](args)
    except (storage.StorageError, backlog_storage.StorageError, ValueError, OSError, csv.Error,
            KeyError, TypeError, IndexError, AttributeError) as exc:
        if args.command in ("upgrade", "version"):
            print(json.dumps({"error": getattr(exc, "rule", "input.invalid"),
                              "detail": getattr(exc, "detail", str(exc))}), file=sys.stderr)
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
