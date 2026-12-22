"""Execution client primitives. Claims are local credentials, never tracked."""
from pathlib import Path
import re
import time
import uuid

import ledger_storage
from .model import Tree, bounded, route
from .storage import atomic, digest, encode, inside, locked, publish, read, ready, require, sha
from .validation import validate
from .views import acceptance, context, dependencies, eligibility, proof, scope, task_version, work_version, live_code


def claims(meta):
    name = inside(meta, "claims.json")
    return read(name) if name.exists() else {}


def overlap(a, b):
    return Path(a).is_relative_to(b) or Path(b).is_relative_to(a)


def claim(root, step, owner, expected, *, ttl=3600):
    root = Path(root).resolve()
    with locked(root) as meta:
        brief = context(root, step)
        step = brief["step"]
        require(expected == brief["version"], "write.stale", step)
        require(brief["eligible"], "claim.ineligible", brief["blockers"])
        require(owner.strip() and 0 < ttl <= 86400, "claim.invalid", owner)
        active = claims(meta)
        for key, other in active.items():
            if key == step or any(overlap(a, b) for a in brief["owns"] for b in other["owns"]):
                require(False, "claim.conflict", f"{key} held by {other['owner']}, "
                        f"verify abandonment before recovering {other['id']}")
        if brief["code"]:
            for name in brief["owns"]:
                inside(Path(brief["code"]["path"]), name)
        token = uuid.uuid4().hex
        active[step] = {"id": uuid.uuid4().hex, "work": work_version(Tree(root), step), "token": sha(token.encode()), "owner": owner,
                        "owns": brief["owns"], "expires": time.time() + ttl, "code": brief["code"]}
        atomic(meta / "claims.json", encode(active))
        return {"step": step, "token": token, "claim": active[step]["id"], "version": expected}


def release(root, step, *, token=None, abandoned=None, reason=None):
    root = Path(root).resolve()
    with locked(root) as meta:
        ready(root)
        active = claims(meta)
        entry = active.get(step)
        require(entry and ((token and sha(token.encode()) == entry["token"])
                           or (abandoned == entry["id"] and reason and reason.strip())),
                "claim.owner", step)
        if abandoned:
            atomic(meta / ("recovered-" + entry["id"] + ".json"),
                   encode({"owner": entry["owner"], "step": step, "reason": reason}))
        del active[step]
        atomic(meta / "claims.json", encode(active))
        return {"released": step}


def owned_changes(entry, current):
    """An explicit refresh may account for local edits under a clean claim's outputs."""
    before = entry["code"]
    if not before or not current or before["state"] != "clean":
        return False
    if any(before[k] != current[k] for k in ("path", "branch", "sha")):
        return False
    root = Path(current["path"])
    tracked = ledger_storage.git_bytes(root, "diff", "--no-renames", "--name-only", "-z", "HEAD")
    others = ledger_storage.git_bytes(root, "ls-files", "--others", "--exclude-standard", "-z")
    changed = [inside(root, path.decode()) for path in (tracked + others).split(b"\0") if path]
    return bool(changed) and all(any(path.is_relative_to(root / name) for name in entry["owns"])
                                 for path in changed)


def checked_write(root, step, token, expected, state, *, evidence=None, interrupt=None):
    """Persist progress and an optional new evidence run. Acceptance is separate."""
    root = Path(root).resolve()
    with locked(root) as meta:
        tree = Tree(root)
        entry = claims(meta).get(step)
        require(entry and sha(token.encode()) == entry["token"] and entry["expires"] > time.time(),
                "claim.expired", step)
        brief = eligibility(tree, step)
        require(expected == brief["version"] and entry["owns"] == brief["owns"], "write.stale", step)
        require(entry["work"] == work_version(tree, step), "write.stale", step)
        if brief["code"] != entry["code"]:
            require(set(brief["blockers"]) <= {"code drift"} and owned_changes(entry, brief["code"]),
                    "write.code", step)
        else:
            require(brief["eligible"], "write.ineligible", step)
        require(not set(state).intersection({"legacy", "run", "evidence"}), "state.reserved", step)
        data = dict(state, run=None)
        changes = {}
        if evidence is not None:
            run = uuid.uuid4().hex
            require(all(evidence.get(k) for k in ("command", "inputs", "outputs", "log_sha256"))
                    and type(evidence["exit"]) is int and "counts" in evidence
                    and re.fullmatch("[0-9a-f]{64}", evidence["log_sha256"]),
                    "evidence.incomplete", step)
            item = dict(evidence, step=step, run=run, version=expected,
                        work=work_version(tree, step), code=brief["code"])
            path = route(step) + "/runs/" + run + ".json"
            changes[path] = encode(item)
            data.update(run=run, evidence=sha(changes[path]))
        if state["status"] == "finished":
            require(evidence and evidence["exit"] == 0 and not any(state.get(k) for k in
                    ("operations", "pending", "blocker")), "evidence.failed", step)
        name = route(step) + "/state.json"
        changes[name] = bounded("state", encode(data))
        validate(root, changes)
        require(live_code(Tree(root)) == brief["code"], "write.stale", step)
        publish(root, changes, replace=[name], interrupt=interrupt)
        return {"version": eligibility(Tree(root), step)["version"], "run": data["run"]}


def accept(root, task, expected, approval, review, *, interrupt=None):
    root = Path(root).resolve()
    with locked(root) as meta:
        tree = Tree(root)
        require(expected == task_version(tree, task), "write.stale", task)
        require(not tree.checkpoint(task) and not tree.has(route(task) + "/invalidated.json"),
                "write.accepted", task)
        require(all(proof(tree, k) for k in dependencies(tree, task)), "dependency.pending", task)
        require(review.strip(), "checkpoint.review", task)
        evidence = {}
        active = claims(meta)
        for step in tree.children(task):
            require(step not in active, "claim.active", step)
            policy = scope(tree, step)
            acceptance(policy, approval)
            state = tree.state(step)
            require(state["status"] == "finished" and state.get("run") and policy["allowed"],
                    "step.unfinished", step)
            path = route(step) + "/runs/" + state["run"] + ".json"
            item = tree.json(path)
            require(item["work"] == work_version(tree, step) and item["code"] == live_code(tree),
                    "evidence.stale", path)
            evidence[path] = state["evidence"]
        cp = {"task": task, "snapshot": expected, "acceptance": approval,
              "review": review, "evidence": evidence}
        changes = {route(task) + "/checkpoint.json": bounded("checkpoint", encode(cp))}
        validate(root, changes)
        publish(root, changes, interrupt=interrupt)
        return {"task": task, "proof": digest(cp)}


def invalidate(root, task, expected, reason):
    root = Path(root).resolve()
    with locked(root):
        tree = Tree(root)
        require(reason.strip() and expected == digest(tree.checkpoint(task)) and tree.checkpoint(task),
                "write.stale", task)
        publish(root, {route(task) + "/invalidated.json": encode({"proof": expected, "reason": reason})})
        return {"invalidated": task}
