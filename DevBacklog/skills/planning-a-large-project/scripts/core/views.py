"""Read-only selection, proof checking, policy resolution and output budgets."""
from pathlib import Path
import re

import ledger_storage
from .model import Tree, route
from .storage import BUDGET, digest, encode, require, sha


def unique(items):
    return list(dict.fromkeys(items))


def dependencies(tree, task):
    prep = tree.descriptor["prep"]
    return unique(tree.get(task)["requires"] + ([prep] if prep and prep != task else []))


def requirements(tree, task):
    values = {}
    for key in tree.get(task)["covers"]:
        name = "requirements/" + key + ".json"
        if tree.has(name):
            values[key] = tree.json(name, "research")
        else:
            owner = next((k for k in tree.children() if key.startswith(k + ".")
                          and key in tree.get(k)["requirements"]), None)
            require(owner, "coverage.missing", key)
            values[key] = tree.get(owner)["requirements"][key]
    return values


def scope(tree, step):
    if step in tree.scopes:
        return tree.scopes[step]
    wave, task, _ = step.split("/")
    records = [tree.get(k) for k in (wave, wave + "/" + task, step)]
    policies = [tree.policy] + [o["policy"] for o in records if "policy" in o]
    checks = unique([c for p in policies + records for c in p.get("checks", [])])
    constraints = unique([c for p in policies for c in p.get("constraints", [])])
    docs = {link: tree.topic(link) for link in unique(
        [link for p in policies + records for link in p.get("docs", [])])}
    tree.scopes[step] = {"authorization": unique([p["authorization"] for p in policies]),
            "allowed": all(p.get("allowed", True) is True for p in policies),
            "human": any(p["human"] for p in policies), "constraints": constraints,
            "checks": checks, "docs": docs}
    return tree.scopes[step]


def child_proofs(tree, task):
    proofs = {}
    for child in tree.get(task).get("children", []):
        name = child["path"]
        require(all(child[k].strip() for k in ("path", "owner", "input", "output", "task", "proof")),
                "child.contract", task)
        other = Tree((tree.root / name).resolve())
        receipt = other.receipt(child["task"])
        require(receipt and receipt["hash"] == child["proof"]
                and not other.has(route(child["task"]) + "/invalidated.json"), "child.pending", name)
        proofs[name] = receipt["hash"]
    return proofs


def inputs(tree, task):
    return {"root": tree.descriptor, "wave": tree.get(task.split("/")[0]), "task": tree.get(task),
            "policy": tree.policy, "deps": {d: proof(tree, d) for d in dependencies(tree, task)},
            "children": child_proofs(tree, task), "requirements": requirements(tree, task)}


def work_version(tree, step):
    task = step.rsplit("/", 1)[0]
    obj = tree.get(step)
    return digest([inputs(tree, task), scope(tree, step), obj,
                   {k: tree.state(k) for k in obj["after"]}])


def step_version(tree, step):
    return digest([work_version(tree, step), tree.state(step)])


def task_version(tree, task):
    return digest([inputs(tree, task),
                   [(step, step_version(tree, step)) for step in tree.children(task)]])


def acceptance(policy, value):
    human = re.fullmatch(r'human "[^"\n]+" \([^()\n]+, \d{4}-\d\d-\d\d\)', value)
    if human:
        words = value.split('"')[1].strip()
        require(words and not words.endswith("?") and words.lower() not in ("no", "decline", "reject"),
                "checkpoint.acceptance", value)
    require(human or (value == "policy boundary" and not policy["human"]),
            "checkpoint.acceptance", value)


def proof(tree, task):
    """An archived dependency needs only its contract, checkpoint and sealed receipt."""
    if task in tree.proofs:
        require(tree.proofs[task] != "visiting", "dependency.cycle", task)
        return tree.proofs[task]
    tree.proofs[task] = "visiting"
    cp = tree.checkpoint(task)
    result = None
    if cp and not tree.has(route(task) + "/invalidated.json"):
        require(cp["task"] == task and cp["acceptance"] and cp["acceptance"] != "pending",
                "checkpoint.proof", task)
        receipt = tree.receipt(task)
        if receipt:
            require(all(tree.has(name) for name in receipt["files"]), "receipt.missing", task)
            require(receipt["binding"] == digest(inputs(tree, task)), "receipt.stale", task)
            result = digest(cp)
        else:
            require(cp["snapshot"] == task_version(tree, task), "checkpoint.stale", task)
            for name, value in cp["evidence"].items():
                require(sha(tree.raw(name)) == value, "evidence.hash", name)
            if "legacy" in cp:
                require(cp["legacy"].startswith("history/v3/checkpoints/") and cp["legacy"] in cp["evidence"]
                        and tree.get(task).get("legacy"), "checkpoint.legacy", task)
            else:
                require(cp["evidence"] and all(inputs(tree, task)["deps"].values()), "evidence.missing", task)
                for step in tree.children(task):
                    require(tree.state(step)["status"] == "finished", "step.unfinished", step)
                    state = tree.state(step)
                    name = route(step) + "/runs/" + str(state["run"]) + ".json"
                    require(cp["evidence"].get(name) == state.get("evidence") and name in cp["evidence"]
                            and tree.json(name)["work"] == work_version(tree, step), "evidence.stale", step)
                    acceptance(scope(tree, step), cp["acceptance"])
            result = digest(cp)
    tree.proofs[task] = result
    return result


def live_code(tree):
    code = tree.descriptor["code"]
    if not code:
        return None
    if tree.code is not None:
        return tree.code
    path = Path(code).resolve()
    require(not tree.root.is_relative_to(path) and not path.is_relative_to(tree.root),
            "storage.overlap", path)
    ledger_storage.require_git_version()
    identity = ledger_storage.code_identity(path)
    identity.pop("observed")
    tree.code = identity
    return identity


def eligibility(tree, step):
    task = step.rsplit("/", 1)[0]
    obj, parent = tree.get(step), tree.get(task)
    state = tree.state(step)
    policy = scope(tree, step)
    reasons = []
    if tree.checkpoint(task) or tree.has(route(task) + "/invalidated.json"):
        reasons.append("closed or invalidated")
    if not policy["checks"]:
        reasons.append("checks required")
    if not policy["allowed"] or not all(a.strip() for a in policy["authorization"]):
        reasons.append("authorization required")
    if parent["baseline"] == "stub":
        reasons.append("expand stub")
    stale = (state["status"] == "finished" and state.get("run") and
             tree.json(route(step) + "/runs/" + state["run"] + ".json")["work"] != work_version(tree, step))
    if not stale and state["status"] not in ("ready", "planned", "in_progress"):
        reasons.append(state["status"])
    for field in ("pending", "operations", "blocker"):
        if state.get(field):
            reasons.append(field)
    requires = {k: proof(tree, k) for k in dependencies(tree, task)}
    reasons.extend(k for k, v in requires.items() if not v)
    for key in obj["after"]:
        prior = tree.state(key)
        if prior["status"] != "finished":
            reasons.append(key)
        elif prior.get("run"):
            name = route(key) + "/runs/" + prior["run"] + ".json"
            if sha(tree.raw(name)) != prior["evidence"] or tree.json(name)["work"] != work_version(tree, key):
                reasons.append("stale prerequisite " + key)
    code = live_code(tree)
    if parent["baseline"] not in ("none", "stub") and (
            not code or not code["sha"].startswith(parent["baseline"]) or code["state"] != "clean"):
        reasons.append("code drift")
    version = digest([step_version(tree, step), code])
    return {"step": step, "version": version, "eligible": not reasons, "blockers": reasons,
            "recheck": bool(stale),
            "depends": requires, "prefers": parent["prefers"], "policy": policy,
            "state": state, "code": code, "owns": obj["owns"]}


def bounded_view(value, kind):
    size = len(encode(value))
    require(size <= BUDGET[kind], "context.overflow",
            f"{kind} needs {size} bytes, cap {BUDGET[kind]}. Block work until all mandatory content fits.")
    return value


def context(root, step, *, since=None, session=None):
    tree = Tree(root)
    step = tree.resolve(step)
    result = eligibility(tree, step)
    task = step.rsplit("/", 1)[0]
    for key, label in [(task.split("/")[0], "wave"), (task, "task"), (step, "action")]:
        result[label] = {k: v for k, v in tree.get(key).items()
                         if k not in {"policy", "checks", "docs", "owns", "requires", "prefers",
                                      "requirements", "aliases", "id"}}
    result["objective"] = tree.descriptor["objective"]
    result["requirements"] = requirements(tree, task)
    result["context_id"] = digest([result, session])
    if since == result["context_id"] and session:
        return bounded_view({"unchanged": True, "step": step, "context_id": since}, "delta")
    return bounded_view(result, "context")


def topic(root, link):
    tree = Tree(root)
    require(link.startswith(("research/", "requirements/", "knowledge/", "@")), "topic.scope", link)
    value = {"source": link, "text": tree.topic(link)}
    return bounded_view(dict(value, change=digest(value)), "topic")


def evidence(root, step, run):
    """Read an immutable execution run by canonical or legacy step ID."""
    from .storage import slug
    tree = Tree(root)
    key = tree.resolve(step)
    name = route(key) + "/runs/" + slug(run) + ".json"
    result = tree.json(name)
    require(result["step"] == key and result["run"] == run, "evidence.identity", name)
    cp = tree.checkpoint(key.rsplit("/", 1)[0])
    if cp and name in cp["evidence"]:
        require(cp["evidence"][name] == sha(tree.raw(name)), "evidence.hash", name)
    return result


def receipt(root, task):
    tree = Tree(root)
    key = tree.resolve(task)
    require(proof(tree, key), "receipt.invalid", key)
    result = tree.receipt(key)
    require(result, "receipt.missing", key)
    return result


def status(tree, key):
    if key.count("/") == 2:
        return tree.state(key)["status"]
    if "/" in key:
        if tree.has(route(key) + "/invalidated.json"):
            return "needs_replan"
        if proof(tree, key):
            return "done"
    states = {status(tree, k) for k in tree.children(key)}
    if states == {"done"}:
        return "done"
    if states == {"finished"}:
        return "review"
    return next((s for s in ("needs_replan", "blocked", "awaiting_acceptance", "review",
                             "in_progress", "suspended", "ready") if s in states), "planned")


def queue(tree):
    items = []
    for wave in tree.children():
        for task in tree.children(wave):
            if tree.checkpoint(task):
                continue
            for step in tree.children(task):
                brief = eligibility(tree, step)
                if brief["eligible"]:
                    penalty = sum(not proof(tree, d) for d in brief["prefers"])
                    items.append((penalty, step))
    return [step for _, step in sorted(items)]


def cost(root, step):
    first = context(root, step, session="measure")
    second = context(root, step, since=first["context_id"], session="measure")
    sizes = [len(encode(v)) for v in (first, second)]
    return {"calls": 2, "bytes": sizes, "total": sum(sizes),
            "repeated_bytes": sum(len(encode({key: value})) for key, value in second.items()
                                  if first.get(key) == value)}
