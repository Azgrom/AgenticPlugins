#!/usr/bin/env python3
"""Resume an explicit ledger or publish one checked execution transition."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

from bridge import (core, decode, encode, ledger_storage, legacy, probe, replay_step,
                    require, slug, views)
import backlog_storage
from boundary import accept, close
from brief import detail, read_brief
from work import Progress, clean


class LedgerPath(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error("Pass exactly one --ledger root")
        setattr(namespace, self.dest, values)


def parser():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("resume", "next", "context", "claim", "start", "record", "suspend", "recover",
                 "check", "evidence", "review", "complete", "close"):
        cmd = commands.add_parser(name, allow_abbrev=False)
        cmd.add_argument("--ledger", required=True, type=Path, action=LedgerPath)
        read = name in ("resume", "next", "context", "evidence")
        if name == "close":
            cmd.add_argument("action", choices=("prepare", "validate", "apply"), nargs="?", default="prepare")
            cmd.add_argument("--task", required=True)
        elif name == "complete":
            group = cmd.add_mutually_exclusive_group(required=True)
            group.add_argument("--task")
            group.add_argument("--step")
        else:
            cmd.add_argument("--step", required=name not in ("resume", "next", "context", "recover"))
        if name != "close":
            cmd.add_argument("--session", required=not read and name != "recover")
            if not read:
                cmd.add_argument("--expected", required=name != "recover")
        if not read and name != "claim":
            cmd.add_argument("--data", help="JSON file or - for stdin. Pass claim tokens on stdin.")
        if name == "resume":
            cmd.add_argument("--since")
        if name == "claim":
            cmd.add_argument("--ttl", type=int, default=3600)
        if name == "recover":
            mode = cmd.add_mutually_exclusive_group()
            mode.add_argument("--abandoned", metavar="CLAIM")
            mode.add_argument("--publication", action="store_true")
            cmd.add_argument("--reason")
        if name == "evidence":
            cmd.add_argument("--run", required=True, dest="evidence")
        if name == "context":
            group = cmd.add_mutually_exclusive_group()
            for key in ("topic", "decision", "requirement", "evidence", "csv"):
                group.add_argument("--" + key)
            cmd.add_argument("--section")
            cmd.add_argument("--where", action="append")
            cmd.add_argument("--columns")
    cli.set_defaults(since=None, step=None, session=None, data=None)
    return cli


def run(args):
    root = args.ledger.resolve()
    cmd = args.command
    if cmd == "recover" and args.publication:
        require(not args.data and not args.step and not args.reason, "recovery.mode",
                "Journal replay is separate from step reconciliation")
        return replay_step(root)
    if probe(root)["version"] == 3:
        return legacy(root, args)
    if args.session:
        slug(args.session)
    if cmd == "context":
        require(not args.section or args.topic or args.decision, "link.section", "Supply --topic or --decision")
        require(not (args.where or args.columns) or args.csv, "csv.slice", "Supply --csv")
    if cmd == "evidence" or (cmd == "context" and any(
            [args.topic, args.decision, args.requirement, args.evidence, args.csv])):
        return detail(root, args)
    if cmd in ("resume", "next", "context"):
        return read_brief(root, args)
    if cmd == "recover":
        if args.abandoned:
            require(args.step and args.reason and args.reason.strip() and not args.data,
                    "claim.abandon", "Confirm the former holder stopped and supply --step and --reason")
            clean(args.reason)
            return core.release(root, core.Tree(root).resolve(args.step),
                                abandoned=args.abandoned, reason=args.reason)
        require(not args.reason, "claim.abandon", "Pass --abandoned CLAIM with --reason")
        if not args.data:
            return read_brief(root, args)
        require(args.session and args.expected and args.step, "recovery.scope",
                "Supply credential, session, step and current expected version")
    data = {}
    if args.data:
        data = decode(sys.stdin.buffer.read() if args.data == "-" else Path(args.data).read_bytes())
        require(isinstance(data, dict), "data.object", "Supply a JSON object")
        require("token" not in data or args.data == "-", "claim.private", "Pass token via stdin")
    if cmd == "close":
        return close(root, args, data)
    if cmd == "complete" and args.task:
        return accept(root, args, data)
    return Progress(root, args, data).run()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = run(args)
        views.bounded_view(result, "context")
        sys.stdout.buffer.write(encode(result))
        return int(bool(result.get("exit")))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError,
            csv.Error, ledger_storage.StorageError, backlog_storage.StorageError) as exc:
        rule = getattr(exc, "rule", "input.invalid")
        diagnostic = {"error": rule, "detail": getattr(exc, "detail", str(exc))}
        if rule == "publication.pending":
            diagnostic["next"] = "Inspect the journal. Use recover --publication for step writes only."
        elif rule.startswith(("root.", "state.", "protocol.", "upgrade.", "legacy.", "input.")):
            diagnostic["next"] = "Read only. Inspect with planning's ledger.py version --ledger PATH and consult migration recovery."
        payload = encode(diagnostic)
        if len(payload) > core.BUDGET["context"]:
            payload = encode({"error": rule, "bytes": len(payload), "detail":
                              "Diagnostic overflow. Block work pending complete planning diagnostics."})
        sys.stderr.buffer.write(payload)
        return 2


if __name__ == "__main__":
    sys.exit(main())
