"""Verify finished steps before handing their parent to planning for acceptance."""
from datetime import date
import re

from bridge import checked_run, core, diagnostics, digest, encode, require
from brief import config, describe, gate
from work import clean, fields, verify


def approval(task, expected, decision, required):
    if decision is None:
        require(not required, "awaiting_acceptance", "Obtain a positive decision on this task and snapshot")
        return "policy boundary"
    fields(decision, ["scope", "snapshot", "words", "source", "date", "decision"])
    words = decision["words"]
    require(decision["decision"] == "approve" and decision["scope"] == task
            and decision["snapshot"] == expected and date.fromisoformat(decision["date"]) <= date.today()
            and not re.search(r'["?\r\n]|\b(no|not|reject\w*|declin\w*|never|unless|if|pending|without|except|but|only|after|until|provided|once|n.t)\b',
                              words, re.I)
            and re.match(r"^(?:yes[.!]?$|(?:yes,\s+)?(?:I\s+)?(?:approve[ds]?|accept(ed|s)?)\b)",
                         words.strip(), re.I)
            and not re.search(r"[()\r\n]", decision["source"]), "approval.scope",
            "Use the user's exact, unequivocal words, source, date and reviewed task version")
    return f'human "{words}" ({decision["source"]}, {decision["date"]})'


def outcomes(tree, task, session, accepted=False):
    receipt = {}
    for key in tree.children(task):
        brief, _ = describe(tree.root, key, session)
        allowed = {"finished"}
        if accepted:
            allowed.add("closed or invalidated")
        if assignee := config(brief).get("assignee"):
            allowed.add("assigned to " + assignee)
        require(not brief.get("claim") and not brief["recheck"] and
                set(brief["blockers"]) <= allowed, "step.stale", key)
        run = checked_run(tree, key)
        verify(tree, key, run, "complete", brief)
        require(run["detail"]["decision"] == "pass", "review.required", key)
        if brief["owns"] or config(brief).get("inputs"):
            require(config(brief).get("receipt") == "sha256", "receipt.configuration", key)
        receipt[key] = [run["inputs"], run["outputs"], run["run"]]
    return receipt


def accept(root, args, data):
    clean(data)
    fields(data, ["delivery", "successor", "invariants", "reviewer"], ["approval"])
    tree = core.Tree(root)
    diagnostics(tree)
    task = tree.resolve(args.task)
    require(task.count("/") == 1 and not tree.checkpoint(task), "task.closed", task)
    require(core.task_version(tree, task) == args.expected, "write.stale", task)
    state = gate(tree, task)
    require(state in ("review", "awaiting_acceptance"), "step.unfinished", task)
    if tree.descriptor["code"]:
        raise core.Error("api.pin_missing", "Planning 4.0 has no checked Git sync and acceptance pin for v4. "
                         "Leave the task in review. Do not use a v3 writer.")
    receipt = outcomes(tree, task, args.session)
    decision = approval(task, args.expected, data.pop("approval", None), state == "awaiting_acceptance")
    review = encode(dict(data, sha256=digest(receipt))).decode().strip()
    require(core.task_version(core.Tree(root), task) == args.expected, "write.stale", task)
    return core.accept(root, task, args.expected, decision, review)


def close(root, args, data):
    tree = core.Tree(root)
    diagnostics(tree)
    task = tree.resolve(args.task)
    require(task.count("/") == 1, "selection.task", task)
    report = core.consolidate(root, "inspect", task)
    if args.action == "prepare":
        if report["receipt"]:
            return {"task": task, "receipt": core.receipt(root, task)["hash"]}
        owners = {}
        for name in sorted(tree.names()):
            if name.startswith(("knowledge/", "requirements/", "research/")):
                if tree.has("history/retired/" + name + ".json"):
                    continue
                kind = next((k for k in ("FDD", "RFC", "ADR", "TRACKER") if k in name.upper()),
                            "requirement" if name.startswith("requirements/") else "domain")
                owners[name] = kind
        return {"task": task, "form": core.consolidate(root, "prepare", task),
                "candidates": owners, "references": report["references"],
                "evidence": report["evidence"], "acceptance": report["acceptance"]}
    require(data, "close.synthesis", "Supply reviewed planning synthesis using --data")
    clean(data)
    if not report["receipt"]:
        outcomes(tree, task, None, accepted=True)
    verified = core.consolidate(root, "validate", task, data)
    if args.action == "apply":
        core.consolidate(root, "apply", task, data)
        require(core.receipt(root, task) == verified, "close.receipt", task)
    return {"task": task, "action": args.action, "receipt": verified["hash"],
            "proof": verified["proof"], "knowledge": verified["knowledge"],
            "open": verified["synthesis"].get("obligations", {}), "project_closed": False}
