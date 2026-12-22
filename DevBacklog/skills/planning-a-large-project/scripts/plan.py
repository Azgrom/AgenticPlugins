#!/usr/bin/env python3
"""Opt-in ledger 4.0 planner. JSON input via --data FILE (or -), JSON output."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

import backlog
import backlog_storage
import core
from core.storage import decode, encode, inside, require
import ledger_storage


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for action in ("init", "inspect", "wave", "task", "step", "expand", "dependencies", "impact",
                   "replan", "validate", "cost", "next", "context", "topic", "index", "consolidate",
                   "claim", "release", "recover", "record", "accept", "invalidate", "merge-check"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--ledger", required=True, type=Path)
        if action == "init":
            cmd.add_argument("--name", required=True)
            cmd.add_argument("--objective", required=True)
            cmd.add_argument("--code")
            cmd.add_argument("--profile", choices=("directory", "orphan-worktree"), default="directory")
        if action in ("inspect", "impact", "cost", "context", "consolidate", "replan", "expand",
                      "dependencies", "claim", "release", "record", "accept", "invalidate", "index", "topic"):
            cmd.add_argument("--id", required=action != "inspect")
        if action in ("init", "wave", "task", "step", "expand", "dependencies", "replan",
                      "consolidate", "record", "accept", "release", "index"):
            cmd.add_argument("--data", required=action != "consolidate", help="JSON file or - for stdin")
        if action in ("task", "step", "expand", "dependencies", "replan", "claim", "record",
                      "accept", "invalidate", "index"):
            cmd.add_argument("--expected", required=True)
        if action in ("expand", "dependencies", "replan", "invalidate"):
            cmd.add_argument("--reason", required=True)
        if action == "claim":
            cmd.add_argument("--owner", required=True)
        if action == "context":
            cmd.add_argument("--since")
            cmd.add_argument("--session")
        if action == "consolidate":
            cmd.add_argument("action", choices=("inspect", "prepare", "validate", "apply"))
        if action == "merge-check":
            cmd.add_argument("--destination", required=True)
            cmd.add_argument("--expected-tip", required=True)
            cmd.add_argument("--incoming", required=True)
            cmd.add_argument("--candidate")
    return cli


def run(args):
    root, cmd = args.ledger.resolve(), args.command
    key = getattr(args, "id", None)
    data = None
    if getattr(args, "data", None):
        data = decode(sys.stdin.buffer.read() if args.data == "-" else Path(args.data).read_bytes())
    if cmd == "init":
        return core.init(root, args.name, args.objective, data, code=args.code, profile=args.profile)
    if cmd in ("wave", "task", "step"):
        required = {"wave": {"wave", "task", "steps"}, "task": {"task", "steps"}, "step": {"steps"}}
        require(set(data) == required[cmd], "create.fields", sorted(required[cmd]))
        return core.add(root, **data, expected=getattr(args, "expected", None))
    if cmd == "inspect":
        return core.inspect(root, key)
    if cmd == "next":
        return core.next_step(root)
    if cmd == "impact":
        return core.impact(root, key)
    if cmd == "context":
        return core.context(root, key, session=args.session, since=args.since)
    if cmd == "cost":
        return core.cost(root, key)
    if cmd == "topic":
        return core.topic(root, key)
    if cmd == "validate":
        return core.validate(root)
    if cmd in ("expand", "replan", "dependencies"):
        if cmd == "dependencies":
            require(set(data) <= {"requires", "prefers", "after"}, "dependency.fields", key)
        return core.replan(root, key, data, args.expected, args.reason, expand=cmd == "expand")
    if cmd == "claim":
        return core.claim(root, key, args.owner, args.expected)
    if cmd == "recover":
        return core.recover(root)
    if cmd == "release":
        return core.release(root, key, **data)
    if cmd == "record":
        return core.checked_write(root, key, expected=args.expected, **data)
    if cmd == "accept":
        return core.accept(root, key, args.expected, **data)
    if cmd == "invalidate":
        return core.invalidate(root, key, args.expected, args.reason)
    if cmd == "index":
        return core.index_domain(root, key, data, args.expected)
    if cmd == "consolidate":
        return core.consolidate(root, args.action, key, data)
    if cmd == "merge-check":
        return core.check_merge(root, args.destination, args.expected_tip, args.incoming, candidate=args.candidate)


def compatible(root, args):
    """Read-only legacy CLI views. Writes use the versioned API."""
    tree = core.Tree(root)
    if args.command == "query":
        if args.csv:
            path = inside(root, args.csv)
            if not path.exists() and tree.descriptor.get("source"):
                path = inside(root, "history/v3/" + args.csv)
            return backlog.query_csv(path, args.where or [], args.columns)
        wanted = tree.resolve(args.task) if args.task else None
        ready = {k.rsplit("/", 1)[0] for k in core.queue(tree)} if args.next else set()
        for key in tree.walk():
            if key.count("/") != 1:
                continue
            obj = tree.get(key)
            status = core.status(tree, key)
            if (key == wanted or key in ready or args.status == status or
                    (args.project and obj.get("project") == args.project) or args.requirement in obj["covers"]):
                print(key, status, key.split("/")[0], obj["title"], sep="  ")
        return 0
    if args.command == "cost":
        key = core.next_step(root)["step"]
        result = core.cost(root, key) if key else {"eligible": 0}
    elif args.command == "validate":
        result = core.validate(root)
    else:
        from core.views import live_code
        require(not getattr(args, "write", False) and not getattr(args, "pin", None),
                "writer.variant", "v4 writes use plan.py")
        result = {"profile": tree.descriptor["profile"], "code": live_code(tree)}
    sys.stdout.buffer.write(encode(result))
    return 0


def main(argv=None):
    try:
        result = run(parser().parse_args(argv))
        sys.stdout.buffer.write(encode(result))
        return 0
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError,
            csv.Error, ledger_storage.StorageError, backlog_storage.StorageError) as exc:
        sys.stderr.buffer.write(encode({"error": getattr(exc, "rule", "input.invalid"),
                                       "detail": getattr(exc, "detail", str(exc))}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
