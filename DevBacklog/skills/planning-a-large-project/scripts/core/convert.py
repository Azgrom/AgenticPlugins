"""Pure v3 -> v4 projection. All source files remain byte-addressable."""
from collections import defaultdict
from graphlib import TopologicalSorter
import re
import tempfile

import backlog_model as model
from .consolidation import make_receipt
from .legacy import fields
from .model import Tree, base, creation, route, routing
from .planning import step, task, wave
from .storage import digest, encode, inside, require, sha, slug
from .validation import validate
from .views import task_version

HISTORY = "history/v3/"
BOX = re.compile(r"^- \[([xX ])\] (\S+)[ \t]*(.*?)(?=^- \[|^## |\Z)", re.M | re.S)


def table(text, heading):
    ids = model.table_first_column(text, heading)
    return {slug(key): next(line for line in text.splitlines() if line.startswith("|")
                            and line.split("|")[1].strip() == key) for key in ids}


def project(root, info):
    state = info["state"]
    profile = state["storage"].split()[0]
    require(profile in ("directory", "orphan-worktree"), "storage.adapter", state["storage"])
    plan = model.read_text(root / "PLAN.md")
    phase_text = plan + ("\n" + model.read_text(root / "phases.md") if (root / "phases.md").exists() else "")
    protocol = model.read_text(root / "PROTOCOL.md")
    classes = {line.split(":")[0]: line for line in model.list_items(protocol, "stop classes")}
    name, _, objective = state[info["variant"]].partition(" — ")
    rows = model.load_all_index(root)
    archived = {r["id"] for r in model.load_archive(root)}
    keys = {r["id"]: "v3-" + slug(r["phase"]) + "/" + slug(r["id"]) for r in rows}
    cursor = model.CURSOR.fullmatch(state["cursor"])
    # Free-text authority cannot be converted to executable permissions by inference.
    exclusions = fields(plan).get("excludes")
    policy = {"authorization": fields(protocol)["authorization"], "checks": [], "human": True,
              "constraints": [exclusions] if exclusions else [], "docs": [HISTORY + "PROTOCOL.md"]}
    code = model.code_path({k: [v] for k, v in state.items()})
    output = base(name, objective or fields(plan)["outcome"], profile, code, policy,
                  prep=keys.get("PREP-01"), source=info["variant"], revision=info["revision"],
                  latest=state["accepted"], selection=cursor["step"], source_hash=digest(info["files"]))
    output["history/manifest.json"] = encode(info)
    routes = defaultdict(dict)
    for path, (expected, _) in info["files"].items():
        data = inside(root, path).read_bytes()
        require(sha(data) == expected, "upgrade.stale", path)
        output[HISTORY + path] = data
        parts = path.split("/")
        domain = parts[0] if len(parts) > 1 else "root"
        if domain == "research" and len(parts) > 2:
            domain += "-" + parts[1]
        routes[domain][path] = HISTORY + path
    for domain, links in routes.items():
        output.update(routing("v3-" + domain, links))
    for rid, text in table(plan, "Requirements").items():
        output[f"requirements/{rid}.json"] = encode({"id": rid, "text": text, "source": HISTORY + "PLAN.md"})
    for phase, text in table(phase_text, "Phases").items():
        output.update(creation(wave("v3-" + phase, text, aliases=[phase], legacy=True), None, []))

    ordered = defaultdict(list)
    for row in rows:
        if row["successor"]:
            require(row["successor"] in keys, "legacy.successor", row["id"])
            ordered[row["successor"]].append(keys[row["id"]])
    finished = {}
    for row in rows:
        old = row["id"]
        key = keys[old]
        require(row["status"] in model.STATUSES and set(row["deps"]) <= keys.keys(), "legacy.row", old)
        require(old not in archived or row["status"] == "done", "legacy.archive", old)
        text = model.read_text(root / row["task"])
        header = fields(text)
        baseline = model.baseline_sha(header.get("baseline")) or model.baseline_kind(header.get("baseline"))
        if baseline == "missing":
            baseline = "none" if row["status"] == "done" else "stub"
        covers = model.split_list(header.get("requirements", "none"))
        obj = task(key, row["title"], aliases=[old], baseline=baseline,
                   requires=[keys[d] for d in row["deps"]], prefers=ordered[old],
                   covers=[] if covers == ["none"] else covers, checks=[header["checks"]],
                   legacy=HISTORY + row["task"], project=row.get("project"), initial=row["status"],
                   policy={"authorization": "Review original scope and ownership before enabling",
                           "allowed": False, "human": True, "checks": [], "constraints": []})
        detail = route(key) + "/legacy.json"
        output[detail] = encode({"fields": header, "row": row, "record": text.partition("## Record")[2]})
        obj["docs"] = [detail]
        steps = []
        first_open = True
        for index, (mark, alias, title) in enumerate(BOX.findall(text), 1):
            require(alias.startswith(old + "."), "legacy.step", alias)
            sid = f"{key}/s{index}"
            steps.append(step(sid, title.strip(), aliases=[alias], legacy=True,
                              after=[steps[-1]["id"]] if steps else []))
            done = mark.lower() == "x"
            status = "finished" if done else "planned"
            if not done and first_open and row["status"] != "done" and old != cursor["task"]:
                status = row["status"]
                first_open = False
            progress = {"run": None, "legacy": True, "checked": done}
            if alias == cursor["step"]:
                require(old == cursor["task"] and row["status"] == cursor["status"], "legacy.cursor", alias)
                if not done:
                    status = row["status"]
                for field in ("operations", "pending", "recovery"):
                    if state[field] != "none":
                        progress[field] = state[field]
            output[route(sid) + "/state.json"] = encode(dict(progress, status=status))
        require(steps, "legacy.steps", old)
        output.update(creation(None, obj, steps))
        if row["status"] == "done":
            path = row["checkpoint"]
            require(path and path.startswith("checkpoints/"), "legacy.checkpoint", old)
            cp = model.parse_keys(model.read_text(inside(root, path)), stop_at_heading=False)
            value = model.first(cp, "acceptance") or ""
            match = model.ACCEPTANCE.fullmatch(value)
            require(match and value != "pending" and len(cp["acceptance"]) == 1 and
                    model.first(cp, "kind") in ("accepted", "planning", "closeout", "replan")
                    and (model.first(cp, "task") or "").split(" / ")[0] == old,
                    "legacy.acceptance", old)
            if cls := match["cls"]:
                require(cls in classes and "stop for human" not in classes[cls].lower(),
                        "legacy.policy", old)
            finished[key] = (value, path, old in archived)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Tree(tmp, output)
        require(cursor["step"] in tree.aliases(), "legacy.cursor", state["cursor"])
        graph = {key: tree.get(key)["requires"] for key in keys.values()}
        for key in TopologicalSorter(graph).static_order():
            if key not in finished:
                continue
            value, path, retired = finished[key]
            evidence = {HISTORY + path: info["files"][path][0]}
            cp = {"task": key, "acceptance": value, "snapshot": task_version(tree, key),
                  "legacy": HISTORY + path, "evidence": evidence}
            output[route(key) + "/checkpoint.json"] = encode(cp)
            if retired:
                sealed = dict(evidence)
                for child in tree.children(key):
                    for file in ("step.md", "state.json"):
                        name = route(child) + "/" + file
                        sealed[name] = sha(tree.raw(name))
                receipt = make_receipt(tree, key, {"legacy": HISTORY + path}, [], sealed, tree.children(key))
                output[route(key) + "/receipt.json"] = encode(receipt)
        result = validate(tmp, output)
        audit(root, tree, info)
        actual = [result["waves"], len(result["coverage"]), result["tasks"], result["accepted"],
                  len(result["archive"])]
        require(actual == [info["counts"][k] for k in ("phases", "requirements", "tasks", "accepted", "archived")],
                "upgrade.difference", actual)
    return output


def audit(source, tree, info):
    """Compare source semantics by aliases, independently of the projection's ID scheme."""
    aliases = tree.aliases()
    archived = {row["id"] for row in model.load_archive(source)}
    for path, (value, _) in info["files"].items():
        require(sha(tree.raw(HISTORY + path)) == value, "upgrade.history", path)
    for row in model.load_all_index(source):
        old = row["id"]
        key = aliases[old]
        item = tree.get(key)
        require(item["requires"] == [aliases[d] for d in row["deps"]]
                and key.split("/")[0] == aliases[row["phase"]] and item["initial"] == row["status"],
                "upgrade.dependency", old)
        original = model.read_text(source / row["task"])
        detail = tree.json(route(key) + "/legacy.json")
        require(detail["row"] == row and detail["record"] == original.partition("## Record")[2],
                "upgrade.record", old)
        boxes = [line for line in original.splitlines() if model.STEP.match(line)]
        require(len(boxes) == len(tree.children(key)), "upgrade.steps", old)
        previous = []
        for line in boxes:
            step_id = aliases[model.STEP.match(line)[1]]
            obj = tree.get(step_id)
            state = tree.state(step_id)
            require(obj["after"] == previous and state["checked"] == (line[3].lower() == "x"),
                    "upgrade.order", line)
            previous = [step_id]
            require(not obj["owns"] and item["policy"]["allowed"] is False, "upgrade.permissions", old)
        checkpoint = tree.checkpoint(key)
        require(bool(checkpoint) == (row["status"] == "done") and
                bool(tree.receipt(key)) == (old in archived), "upgrade.status", old)
        if checkpoint:
            keys = model.parse_keys(model.read_text(source / row["checkpoint"]), stop_at_heading=False)
            require(checkpoint["acceptance"] == model.first(keys, "acceptance"), "upgrade.approval", old)
    state = info["state"]
    selected = tree.state(aliases[model.CURSOR.fullmatch(state["cursor"])["step"]])
    for field in ("operations", "pending", "recovery"):
        require(selected.get(field, "none") == state[field], "upgrade.pending", field)
    require(tree.descriptor["revision"] == info["revision"] and
            tree.descriptor["latest"] == state["accepted"], "upgrade.revision", source)
