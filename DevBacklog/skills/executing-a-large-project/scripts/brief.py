"""Selection, artifact identities and bounded, read-only execution views."""
import contextlib
import hashlib
import io
from pathlib import Path
import shlex
import time

from bridge import (active, checked_run, core, diagnostics, digest, execution, inside,
                    ledger, require, route, slug, views)


def config(brief):
    """Execution extensions are part of the versioned record, never a local override."""
    data = {}
    for record in ("wave", "task", "action"):
        settings = brief[record].get("execution", {})
        require(isinstance(settings, dict) and set(settings) <= {
            "workspace", "receipt", "inputs", "profiles", "assignee"}, "execution.fields", record)
        for key, value in settings.items():
            require(key not in data or data[key] == value, "execution.conflict", key)
            data[key] = value
    if "assignee" in data:
        slug(data["assignee"])
    return data


def stamp(path):
    require(not path.is_symlink(), "artifact.symlink", path)
    if path.is_dir():
        return digest({p.name: stamp(p) for p in sorted(path.iterdir()) if p.name != ".git"})
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_nlink == 1, "artifact.unsafe", path)
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return digest([path.stat().st_mode, h.hexdigest()])


def artifacts(root, brief):
    cfg = config(brief)
    code = brief["code"]
    inputs = cfg.get("inputs", [])
    require(isinstance(inputs, list) and all(isinstance(k, str) for k in inputs), "execution.inputs", inputs)
    path = code["path"] if code else cfg.get("workspace")
    if code:
        require("workspace" not in cfg and Path(path) == Path(brief["code"]["path"]).resolve(),
                "workspace.override", path)
    if not path:
        return {"inputs": digest([]), "outputs": digest([]), "missing": [],
                "unbound": bool(inputs or brief["owns"])}
    base = Path(path)
    require(base.is_absolute() and base.resolve() == base and base.is_dir()
            and not root.is_relative_to(base) and not base.is_relative_to(root), "workspace.invalid", path)
    if not code:
        require(not any((p / ".git").is_file() or (p / ".git/HEAD").is_file() for p in (base, *base.parents)),
                "workspace.git", "Bind the Git worktree through the planner's code descriptor")
    found = {key: stamp(inside(base, key)) for key in inputs + brief["owns"]}
    return {"inputs": digest([code, {k: found[k] for k in inputs}]),
            "outputs": digest({k: found[k] for k in brief["owns"]}),
            "missing": [k for k, value in found.items() if value is None]}


def fresh(item, identity, code):
    return (item["inputs"] == identity["inputs"] and item["outputs"] == identity["outputs"]
            and item["code"] == code and not identity["missing"] and not identity.get("unbound"))


def required_outputs(tree, task, action):
    """Recheck available execution receipts at the entry boundary."""
    for dep in views.dependencies(tree, task):
        if tree.checkpoint(dep) and not tree.receipt(dep):
            yield from tree.children(dep)
    yield from action["after"]


def assignment(tree, key):
    wave, task, _ = key.split("/")
    return config({"wave": tree.get(wave), "task": tree.get(wave + "/" + task),
                   "action": tree.get(key)}).get("assignee")


def select(tree, args, claims):
    if args.step:
        key = tree.resolve(args.step)
        require(key.count("/") == 2, "selection.step", key)
        return key, "explicit"
    own = [k for k, entry in claims.items() if entry["owner"] == args.session]
    require(len(own) <= 1, "selection.ambiguous", "Multiple assignments. Pass --step.")
    if own:
        return own[0], "claim"
    eligible = core.queue(tree)
    attention, fallback = [], []
    # Only open tasks participate. A sealed task costs one checkpoint lookup, independent of history.
    for wave in tree.children():
        for task in tree.children(wave):
            if tree.checkpoint(task):
                if tree.has(route(task) + "/invalidated.json"):
                    attention.append(tree.children(task)[0])
                continue
            finished = []
            for key in tree.children(task):
                state = tree.state(key)
                if state.get("session") == args.session and args.session and state["status"] == "in_progress":
                    if key not in claims:
                        return key, "handoff"
                if state["status"] == "finished":
                    finished.append(key)
                elif state["status"] in ("blocked", "awaiting_acceptance", "review", "needs_replan"):
                    attention.append(key)
                else:
                    fallback.append(key)
            if finished and len(finished) == len(tree.children(task)):
                attention.append(finished[0])
    delayed, available = [], []
    for key in eligible:
        if assignment(tree, key) not in (None, args.session):
            continue
        paths = tree.get(key)["owns"]
        if any(k == key or any(execution.overlap(a, b) for a in paths for b in entry["owns"])
               for k, entry in claims.items()):
            continue
        state = tree.state(key)
        if state.get("operation") or state.get("phase") == "suspended":
            delayed.append(key)
        else:
            available.append(key)
    if delayed and args.command != "next":
        return delayed[0], "handoff"
    if available:
        return available[0], "preferred order"
    remaining = delayed + attention + fallback
    return (remaining[0], "attention") if remaining else (None, "no open steps")


def gate(tree, task):
    if tree.checkpoint(task):
        return "accepted" if core.proof(tree, task) else "needs_replan"
    children = tree.children(task)
    require(children, "parent.empty", task)
    if all(tree.state(k)["status"] == "finished" for k in children):
        if any(views.scope(tree, k)["human"] or tree.state(k).get("stop") for k in children):
            return "awaiting_acceptance"
        return "review"
    return "open"


def advise(brief):
    if brief["phase"] == "needs_replan" or brief["boundary"] == "needs_replan":
        return "Stop and replan the affected scope with planning-a-large-project"
    if brief["boundary"] == "accepted":
        return "Use close for consolidation or select the next open step"
    if brief["blockers"]:
        if brief.get("claim"):
            return "Verify the holder stopped before recover --abandoned " + brief["claim"]["id"]
        if brief["boundary"] == "awaiting_acceptance":
            return "Obtain positive scoped human approval before complete --task"
        if brief["boundary"] == "review":
            return "Verify delivery and successor entry before complete --task"
        return "Reconcile blockers with recover before continuing"
    if not brief.get("claim"):
        if brief.get("recovery_only"):
            return "Claim only to reconcile the interruption. Do not repeat work."
        return "Claim this step after verifying scope and authority"
    if brief.get("stale"):
        return "Run check again on the final artifacts"
    return {"checking": "Reconcile check effects with recover",
            "suspended": "Use recover after inspecting actual effects",
            "operation": "Observe the existing job with record. Never retry unknown effects",
            "checked": "Review final outputs with review",
            "reviewed": "Use complete --step",
            "review": "Resolve findings and run check again",
            "working": "Perform the action within owns and record progress"}.get(brief["phase"], "Use start after pre-flight")


def describe(root, key, session, priority="explicit"):
    tree = core.Tree(root)
    b = core.context(root, key, session=session)
    version = b["version"]
    key = b["step"]
    task = key.rsplit("/", 1)[0]
    cfg = config(b)
    state = b["state"]
    current = artifacts(root, b)
    b.update(storage=diagnostics(tree), priority=priority, artifacts=current,
             boundary=gate(tree, task), phase=state.get("phase", state["status"]),
             task_version=core.task_version(tree, task))
    if b["boundary"] == "awaiting_acceptance":
        b["stops"] = {k: tree.state(k).get("stop") or "human approval required"
                      for k in tree.children(task) if tree.state(k).get("stop") or views.scope(tree, k)["human"]}
    problems = b["blockers"]
    claims = active(tree)
    entry = claims.get(key)
    if entry:
        b["claim"] = {k: entry[k] for k in ("owner", "id", "expires")}
        if entry["owner"] != session:
            problems.append("claimed by " + entry["owner"])
        if entry["expires"] <= time.time():
            problems.append("expired claim, verify abandonment")
        if entry["work"] != views.work_version(tree, key):
            problems.append("claim scope changed")
    for other, holder in claims.items():
        if other != key and any(execution.overlap(a, c) for a in b["owns"] for c in holder["owns"]):
            problems.append(f"overlap with {other} held by {holder['owner']}, verify abandonment of {holder['id']}")
    if cfg.get("assignee") not in (None, session):
        problems.append("assigned to " + cfg["assignee"])
    if current.get("unbound"):
        problems.append("workspace required for inputs or outputs")
    elif not b["code"] and (cfg.get("inputs") or b["owns"]) and cfg.get("receipt") != "sha256":
        problems.append("configure a sha256 workspace receipt")
    if set(cfg.get("inputs", [])) & set(current["missing"]):
        problems.append("missing input")
    if b["code"]:
        require(Path(tree.descriptor["code"]).resolve() == Path(b["code"]["path"]),
                "storage.toplevel", tree.descriptor["code"])
        if b["code"]["state"] != "clean":
            if entry and entry["owner"] == session and execution.owned_changes(entry, b["code"]):
                if "code drift" in problems:
                    problems.remove("code drift")
                b["drift"] = "Claimed outputs changed. Verify before publishing."
            elif "code drift" not in problems:
                problems.append("code drift")
        if entry and entry["code"] != b["code"] and not b.get("drift"):
            problems.append("claim code changed")
    for prior in required_outputs(tree, task, b["action"]):
        item = checked_run(tree, prior)
        if item and item.get("kind") == "complete":
            prev = core.context(root, prior)
            if not fresh(item, artifacts(root, prev), prev["code"]):
                problems.append("stale prerequisite output " + prior)
    last = checked_run(tree, key)
    if last and last.get("kind") in ("check", "review", "complete"):
        if not fresh(last, current, b["code"]) or last["work"] != views.work_version(tree, key):
            b["stale"] = "Final evidence changed. Recheck before completion."
            if state["status"] == "finished" and not b["recheck"]:
                problems.append("stale finished output")
        if last["exit"]:
            b["failed"] = [row for row in last.get("results", []) if row["exit"]]
    continuation = ["python3", "-B", "scripts/execute.py", "context", "--ledger", str(root)]
    if last:
        b["detail"] = shlex.join(continuation + ["--step", key, "--evidence", last["run"]])
    links = [link for obj in (b["wave"], b["task"], b["action"]) for link in obj.get("research", [])]
    if links:
        b["topic"] = shlex.join(continuation + ["--topic", links[0]])
    if any(reason.startswith(("code drift", "claim scope", "claim code", "missing input", "stale ",
                              "workspace required", "configure a sha256", "expand stub")) for reason in problems):
        b["phase"] = "needs_replan"
    if b["phase"] != "needs_replan":
        if state.get("operation"):
            b["phase"] = "checking" if state["operation"].get("kind") == "check" else "operation"
        elif state["status"] == "in_progress" and state.get("session") != session:
            b["phase"] = "suspended"
    if b["phase"] in ("operation", "checking", "suspended"):
        b["recovery_only"] = True
    b["eligible"] = not problems and not b.get("recovery_only")
    b["next"] = advise(b)
    b["version"] = digest([version, current])
    del b["context_id"]
    b["context_id"] = digest([b, session])
    return views.bounded_view(b, "context"), version


def read_brief(root, args):
    tree = core.Tree(root)
    key, priority = select(tree, args, active(tree))
    if not key:
        return {"step": None, "next": "Review accepted outcomes and project gates"}
    b, _ = describe(root, key, args.session, priority)
    if args.command == "next":
        fields = ("step", "version", "eligible", "priority", "phase", "boundary", "blockers", "next")
        result = {k: b[k] for k in fields}
        for field in ("failed", "stale", "drift", "stops", "recovery_only"):
            if field in b:
                result[field] = b[field]
        for field in ("pending", "blocker", "operations", "operation", "stop", "failure", "finding"):
            if field in b["state"]:
                result[field] = b["state"][field]
        return views.bounded_view(result, "next")
    if args.session and args.since == b["context_id"]:
        return views.bounded_view({"unchanged": True, "step": key, "context_id": args.since}, "delta")
    return b


def detail(root, args):
    tree = core.Tree(root)
    if args.evidence:
        require(args.step, "selection.step", "Supply --step with --evidence")
        key = tree.resolve(args.step)
        data = (checked_run(tree, key) if args.evidence == tree.state(key).get("run")
                else core.evidence(root, key, args.evidence))
        value = {"source": [data["step"], args.evidence], "evidence": data}
    elif args.csv:
        name = args.csv
        if tree.descriptor.get("source") and not tree.has(name):
            name = "history/v3/" + name
        require(name.endswith(".csv") and args.where, "csv.slice", "Supply a CSV and --where COLUMN=VALUE")
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            ledger.query_csv(inside(root, name), args.where, args.columns)
        value = {"source": name, "where": args.where, "csv": text.getvalue()}
    elif args.requirement:
        rid = slug(args.requirement)
        if tree.has(f"requirements/{rid}.json"):
            return core.topic(root, f"requirements/{rid}.json")
        matches = [k for k in tree.children() if rid.startswith(k + ".") and rid in tree.get(k)["requirements"]]
        require(len(matches) == 1, "requirement.missing", rid)
        value = {"source": matches[0], "requirement": rid, "text": tree.get(matches[0])["requirements"][rid]}
    else:
        link = args.topic or args.decision
        if args.section:
            require("#" not in link and args.section.strip(), "link.section", link)
            link += "#" + args.section
        return core.topic(root, link)
    return views.bounded_view(dict(value, change=digest(value)), "topic")
