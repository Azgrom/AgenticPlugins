"""Planning operations own contracts only. Execution never edits a shared cursor."""
from pathlib import Path
import uuid

import ledger_storage
from .model import Tree, TEMPLATES, base, contract, creation, record, route, routing
from .storage import digest, encode, locked, publish, read, ready, require, slug
from .validation import validate
from .views import bounded_view, eligibility, queue, status, task_version


def wave(key, title, **data):
    return dict({"id": slug(key), "title": title, "aliases": [], "requirements": {}}, **data)


def task(key, title, **data):
    require(key.count("/") == 1, "task.id", key)
    return dict({"id": key, "title": title, "aliases": [], "requires": [], "prefers": [],
                 "covers": [], "baseline": "stub", "checks": []}, **data)


def step(key, title, **data):
    require(key.count("/") == 2, "step.id", key)
    return dict({"id": key, "title": title, "aliases": [], "after": [], "owns": []}, **data)


def init(root, name, objective, policy, *, code=None, profile="directory"):
    root = Path(root).resolve()
    require(profile in ("directory", "orphan-worktree"), "storage.profile", profile)
    require(not root.exists() or not any(root.iterdir()), "init.nonempty", root)
    if code:
        code = Path(code).resolve()
        require(not root.is_relative_to(code) and not code.is_relative_to(root), "storage.overlap", code)
        ledger_storage.require_git_version()
        ledger_storage.code_identity(code)
    changes = base(name, objective, profile, str(code) if code else None, policy)
    steps = []
    for suffix, title in read(TEMPLATES / "preparation.json"):
        steps.append(step("prep/prepare/" + suffix, title, after=[steps[-1]["id"]] if steps else []))
    changes.update(creation(wave("prep", "Preparation"),
                            task("prep/prepare", "Verify the executable plan", aliases=["PREP-01"],
                                 baseline="none", checks=["validate"]), steps))
    with locked(root):
        ready(root)
        validate(root, changes)
        if profile == "orphan-worktree":
            require(code, "storage.code", "orphan-worktree requires code")
            ledger_storage.create_orphan_worktree(code, name, root, None)
        else:
            root.mkdir(parents=True, exist_ok=True)
            require(not any(root.iterdir()), "init.nonempty", root)
        publish(root, changes)
    return {"ledger": str(root), "first": steps[0]["id"]}


def add(root, *, wave=None, task=None, steps=(), expected=None):
    root = Path(root).resolve()
    with locked(root):
        tree = Tree(root)
        changes = creation(wave, task, list(steps))
        require(steps and (task or not wave), "parent.empty", "supply children")
        if task:
            require(all(s["id"].rsplit("/", 1)[0] == task["id"] for s in steps), "step.parent", task["id"])
        if wave:
            require(task["id"].split("/")[0] == wave["id"], "task.parent", wave["id"])
        else:
            parent = (task or steps[0])["id"].rsplit("/", 1)[0]
            require(all(s["id"].startswith(parent + "/") for s in steps), "step.parent", parent)
            require(expected == version(tree, parent), "write.stale", parent)
            require(not tree.checkpoint(parent), "write.accepted", parent)
        require(not any(tree.has(n) for n in changes), "id.duplicate", next(iter(changes)))
        validate(root, changes)
        publish(root, changes)
    return {"created": sorted(changes)}


def version(tree, key):
    if key.count("/") == 0:
        return digest([tree.get(key), tree.children(key)])
    if key.count("/") == 1:
        return task_version(tree, key)
    return eligibility(tree, key)["version"]


def inspect(root, key=None):
    tree = Tree(root)
    if key and key.startswith("@"):
        prefix = f"routes/{slug(key[1:])}/"
        pages = {n: tree.json(n) for n in tree.names() if n.startswith(prefix)}
        return {"domain": key[1:], "version": digest(pages), "pages": len(pages)}
    if key:
        key = tree.resolve(key)
        if key.count("/") == 1 and (receipt := tree.receipt(key)):
            return {"record": tree.get(key), "status": status(tree, key), "receipt": receipt["hash"]}
        return {"record": tree.get(key), "status": status(tree, key), "version": version(tree, key)}
    return {"descriptor": tree.descriptor, "waves": tree.children()}


def next_step(root):
    tree = Tree(root)
    candidates = queue(tree)
    value = {"step": candidates[0] if candidates else None, "eligible": len(candidates)}
    if candidates:
        value["version"] = version(tree, candidates[0])
    return bounded_view(value, "next")


def replan(root, key, patch, expected, reason, *, expand=False):
    root = Path(root).resolve()
    with locked(root):
        tree = Tree(root)
        obj = tree.get(key)
        require(expected == version(tree, key), "write.stale", key)
        require(reason.strip() and patch and not {"id", "aliases", "legacy"}.intersection(patch),
                "replan.scope", key)
        require(not tree.checkpoint("/".join(key.split("/")[:2])), "write.accepted", key)
        changed = {**obj, **patch}
        if expand:
            require(obj["baseline"] == "stub" and changed["baseline"] != "stub" and changed["checks"],
                    "expand.incomplete", key)
        name = contract(key)
        log = route(key) + "/replans/" + uuid.uuid4().hex + ".json"
        changes = {name: record(changed), log: encode({"before": obj, "reason": reason, "after": digest(changed)})}
        validate(root, changes)
        new_version = version(Tree(root, changes), key)
        publish(root, changes, replace=[name])
        return {"revision": log, "version": new_version}


def index_domain(root, domain, entries, expected):
    root = Path(root).resolve()
    with locked(root):
        tree = Tree(root)
        prefix = f"routes/{slug(domain)}/"
        old = {n: tree.json(n) for n in tree.names() if n.startswith(prefix)}
        require(expected == digest(old), "write.stale", domain)
        links = {key: target for page in old.values() for key, target in page.get("links", {}).items()}
        require(not links.keys() & entries.keys(), "route.duplicate", domain)
        changes = routing(domain, links | entries)
        validate(root, changes)
        publish(root, changes, replace=old)
    return {"domain": domain, "version": digest({k: read(root / k) for k in changes})}
