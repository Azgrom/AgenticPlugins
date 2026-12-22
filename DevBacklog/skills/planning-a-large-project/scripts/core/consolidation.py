"""Close accepted work into a compact, individually addressable receipt."""
from pathlib import Path

from .model import Tree, contract, route
from .storage import digest, encode, locked, publish, require, sha
from .validation import validate
from .views import inputs, proof

OWNERS = {"FDD", "RFC", "ADR", "TRACKER", "requirement", "domain"}


def make_receipt(tree, task, synthesis, knowledge, files, supersedes):
    obj = tree.get(task)
    body = {"task": task, "aliases": obj["aliases"], "proof": digest(tree.checkpoint(task)),
            "binding": digest(inputs(tree, task)), "knowledge": knowledge, "files": files,
            "steps": {k: tree.get(k)["aliases"] for k in tree.children(task)},
            "synthesis": synthesis, "supersedes": supersedes}
    return dict(body, hash=digest(body))


def inventory(tree, task):
    require(proof(tree, task), "consolidate.unaccepted", task)
    obj = tree.get(task)
    cp = tree.checkpoint(task)
    return {"task": task, "outcome": obj["title"], "proof": digest(cp), "acceptance": cp["acceptance"],
            "evidence": cp["evidence"], "references": obj.get("docs", []),
            "obligations": obj.get("obligations", []), "requirements": obj["covers"]}


def consolidate(root, action, task, proposal=None, *, interrupt=None):
    root = Path(root).resolve()
    require(action in ("inspect", "prepare", "validate", "apply"), "consolidate.action", action)
    if action == "apply":
        with locked(root):
            return process(root, action, task, proposal, interrupt)
    return process(root, action, task, proposal, None)


def process(root, action, task, proposal, interrupt):
    tree = Tree(root)
    task = tree.resolve(task)
    report = inventory(tree, task)
    prior = tree.receipt(task)
    if action == "inspect":
        return dict(report, receipt=prior)
    if prior:
        require(not proposal or proposal == prior["synthesis"], "receipt.immutable", task)
        return prior
    if action == "prepare":
        return {"proof": report["proof"], "need": "", "approach": "", "change": "", "reviewer": "",
                "owners": [], "obligations": {k: "" for k in report["obligations"]}, "retire": []}
    require(proposal and proposal["proof"] == report["proof"], "consolidate.stale", task)
    for key in ("need", "approach", "change", "reviewer"):
        require(proposal[key].strip(), "consolidate.review", key)
    destinations = {}
    for owner in proposal["owners"]:
        link = owner["link"]
        require(owner["kind"] in OWNERS and owner["source"].strip() and owner["uncertainty"].strip()
                and link.startswith(("knowledge/", "research/", "requirements/")),
                "knowledge.owner", link)
        require(link not in destinations and tree.topic(link).strip(), "knowledge.reference", link)
        destinations[link] = owner["kind"]
    require(destinations, "knowledge.missing", task)
    obligations = proposal["obligations"]
    require(set(obligations) == set(report["obligations"]) and all(
        destinations.get(link) == "TRACKER" for link in obligations.values()), "obligation.unassigned", task)
    files = dict(report["evidence"])
    for name, value in files.items():
        require(sha(tree.raw(name)) == value, "evidence.hash", name)
    for key in tree.children(task):
        for name in (contract(key), route(key) + "/state.json"):
            if tree.has(name):
                files[name] = sha(tree.raw(name))
    for link in report["references"]:
        tree.topic(link)
    retired = proposal["retire"]
    for name in retired:
        require(name.startswith("research/") and name in tree.get(task).get("research", []),
                "consolidate.ownership", name)
        require(not any(link.partition("#")[0] == name for link in destinations), "knowledge.active", name)
        for path in tree.names():
            if path in retired or path.startswith(("history/", route(task) + "/")):
                continue
            if path.endswith((".md", ".json")):
                require(name.encode() not in tree.raw(path), "knowledge.inbound", path)
        files[name] = sha(tree.raw(name))
    receipt = make_receipt(tree, task, proposal, sorted(destinations), files, retired + tree.children(task))
    changes = {route(task) + "/receipt.json": encode(receipt)}
    for name in retired:
        changes["history/retired/" + name + ".json"] = encode({"receipt": task, "hash": files[name]})
    validate(root, changes)
    if action == "apply":
        publish(root, changes, interrupt=interrupt)
    return receipt
