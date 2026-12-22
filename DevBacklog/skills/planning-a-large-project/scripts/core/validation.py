"""Full audits run on explicit validation, planning overlays, migration and merge."""
from graphlib import CycleError, TopologicalSorter
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote

import backlog_model
from .model import (ROOT_INDEX, WAVE_INDEX, Tree, bounded, check_list, contract, route, routing)
from .storage import Error, digest, relative, require, sha, slug
from .views import dependencies, proof, scope


def check_links(tree, name, text):
    for target in backlog_model.links(text):
        link = unquote(target)
        path = posixpath.normpath((Path(name).parent / link).as_posix())
        require(not link.startswith("/") and tree.has(relative(path))
                and not tree.has("history/retired/" + path + ".json"),
                "link.missing", f"{name} -> {link}")


def check_routes(tree, names):
    domains = {n.split("/")[1] for n in names if n.startswith("routes/")}
    for domain in domains:
        prefix = f"routes/{slug(domain)}/"
        actual = {n for n in names if n.startswith(prefix)}
        entries = {}
        for name in actual:
            page = tree.json(name, "domain")
            for key, target in page.get("links", {}).items():
                require(key not in entries and tree.has(relative(target)), "route.target", key)
                entries[key] = target
        expected = routing(domain, entries)
        require(actual == expected.keys() and all(tree.raw(n) == data for n, data in expected.items()),
                "route.reachability", domain)


def validate(root, changes=None):
    tree = Tree(root, changes)
    require(tree.json("index.json", "index") == ROOT_INDEX, "index.root", root)
    require(tree.descriptor["objective"].strip(), "root.objective", root)
    names = tree.names()
    check_routes(tree, names)
    if tree.descriptor.get("source"):
        manifest = tree.json("history/manifest.json")["files"]
        require(tree.descriptor["source_hash"] == digest(manifest), "history.manifest", root)
        for path, (value, _) in manifest.items():
            require(sha(tree.raw("history/v3/" + path)) == value, "history.hash", path)
    aliases = tree.aliases()
    keys = set(tree.walk())
    tasks = {k for k in keys if k.count("/") == 1}
    require(tasks, "parent.empty", "waves")
    graph = {}
    covered = {}
    requirements = {}
    expected = set()
    for name in names:
        if name.startswith("requirements/"):
            entry = tree.json(name, "research")
            require(name == "requirements/" + slug(entry["id"]) + ".json", "requirement.route", name)
            requirements[entry["id"]] = entry["text"]
        if name.startswith(("research/", "knowledge/")):
            text = bounded("research", tree.raw(name)).decode()
            if name.endswith(".md"):
                check_links(tree, name, text)
    archived = []
    for key in sorted(keys):
        obj = tree.get(key)
        expected.add(contract(key))
        if key.count("/") < 2:
            require("owns" not in obj and "after" not in obj, "step.fields", key)
        if key.count("/") != 1:
            require(not {"requires", "prefers", "covers", "baseline", "children"} & obj.keys(),
                    "task.fields", key)
        if key.count("/") != 0:
            require("requirements" not in obj, "wave.fields", key)
        if not (key.count("/") == 1 and tree.receipt(key)):
            for link in obj.get("docs", []) + obj.get("research", []):
                tree.topic(link)
        if not obj.get("legacy"):
            check_links(tree, contract(key), str(obj))
        if key.count("/") == 0:
            require(tree.children(key), "parent.empty", key)
            require(tree.json(route(key) + "/index.json", "index") == WAVE_INDEX, "index.wave", key)
            for rid, definition in obj["requirements"].items():
                require(rid.startswith(key + ".") and slug(rid) not in requirements and rid not in aliases
                        and isinstance(definition, str) and definition.strip(),
                        "requirement.duplicate", rid)
                requirements[rid] = definition
        elif key in tasks:
            deps = check_list(obj["requires"], key)
            prefers = check_list(obj["prefers"], key)
            require(set(deps + prefers) <= tasks and key not in prefers, "dependency.missing", key)
            graph[key] = dependencies(tree, key)
            require(set(graph[key]) <= tasks, "dependency.prep", key)
            require(obj["baseline"] in ("none", "stub") or re.fullmatch("[0-9a-f]{7,40}", obj["baseline"]),
                    "task.baseline", key)
            check_list(obj["checks"], key)
            for rid in check_list(obj["covers"], key):
                covered.setdefault(rid, []).append(key)
            if receipt := tree.receipt(key):
                archived.append(key)
                require(receipt["steps"] and receipt["aliases"] == obj["aliases"]
                        and set(receipt["steps"]) == set(tree.children(key)), "receipt.structure", key)
                for step, old in receipt["steps"].items():
                    require(tree.get(step)["aliases"] == old, "receipt.alias", step)
                    expected.add(contract(step))
                for name, value in receipt["files"].items():
                    require(sha(tree.raw(name)) == value, "receipt.evidence", name)
                for link in receipt["knowledge"]:
                    tree.topic(link)
            else:
                require(tree.children(key), "parent.empty", key)
        else:
            after = check_list(obj["after"], key)
            require(all(k in keys and k.rsplit("/", 1)[0] == key.rsplit("/", 1)[0] for k in after),
                    "step.after", key)
            graph[key] = after
            for name in check_list(obj["owns"], key):
                relative(name)
                require(not set(name) & set("*?[]"), "owns.literal", name)
            scope(tree, key)
            state = tree.state(key)
            if state["status"] == "finished" and "legacy" not in state:
                run = route(key) + "/runs/" + slug(state["run"]) + ".json"
                evidence = tree.json(run)
                require(sha(tree.raw(run)) == state["evidence"] and evidence["step"] == key
                        and evidence["run"] == state["run"] and evidence["exit"] == 0, "evidence.failed", key)
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise Error("dependency.cycle", exc.args[1]) from exc
    require(covered.keys() == requirements.keys(), "coverage.mismatch", sorted(covered.keys() ^ requirements.keys()))
    for name in names:
        if name.startswith("waves/") and name.endswith(("/task.md", "/wave.md", "/step.md")):
            require(name in expected, "record.unreachable", name)
        if name.startswith("waves/") and name.endswith(("/state.json", "/checkpoint.json", "/receipt.json")):
            owner = name.rsplit("/", 1)[0]
            kind = "step" if name.endswith("/state.json") else "task"
            require(f"{owner}/{kind}.md" in expected, "record.unreachable", name)
    for key in order:
        if key in tasks:
            proof(tree, key)
    return {"valid": True, "waves": len(tree.children()), "tasks": len(tasks),
            "accepted": sum(bool(proof(tree, key)) for key in tasks), "archive": sorted(archived),
            "coverage": covered, "aliases": len(aliases)}


def impact(root, key):
    tree = Tree(root)
    key = tree.resolve(key)
    tasks = [t for t in tree.walk() if t.count("/") == 1]
    affected = {key}
    if "/" not in key:
        affected.update(t for t in tasks if t.startswith(key + "/"))
    elif key.count("/") == 2:
        affected.add(key.rsplit("/", 1)[0])
    while True:
        added = {t for t in tasks if affected.intersection(dependencies(tree, t))} - affected
        if not added:
            return sorted(affected)
        affected.update(added)
