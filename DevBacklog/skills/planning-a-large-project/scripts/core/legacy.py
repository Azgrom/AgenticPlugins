"""Frozen contract identities. No guessing the writer from a file or branch name."""
from pathlib import Path

import backlog_model as model
from .storage import (API, BUDGET, LIMITS, SKILL, inside, read, ready, require, sha, slug,
                      snapshot)

V3 = {
    "ledger": ("ledger-v3.md", "28955f36a3dc88cc62fbeced2c8a4759cb0e0626e3b2012f4153a92172c0a784"),
    "backlog": ("contract.md", "85d37a7b64ec18e3c9a2195afde1b9098ef0ffc6255bddac6163a29d85221d56"),
}
FINGERPRINT = sha((SKILL / "assets/v4.schema.json").read_bytes())


def versions():
    return {"api": API, "fingerprint": FINGERPRINT, "v3": {k: v[1] for k, v in V3.items()},
            "limits": LIMITS, "budgets": BUDGET}


def fields(text):
    keys = model.parse_keys(text)
    for name, values in keys.items():
        require(len(values) == 1, "legacy.duplicate", name)
    return {name: values[0] for name, values in keys.items()}


def probe(root):
    root = Path(root).resolve()
    ready(root)
    if inside(root, "ledger.json").exists():
        require(not (root / "STATE.md").exists(), "root.ambiguous", root)
        data = read(root / "ledger.json")
        require(isinstance(data, dict) and data.get("version") == 4 and data.get("api") == API
                and data.get("fingerprint") == FINGERPRINT, "root.version", root)
        require(all(k in data for k in ("name", "profile", "objective", "code", "prep"))
                and data["profile"] in ("directory", "orphan-worktree") and slug(data["name"])
                and (data["profile"] == "directory" or data["code"])
                and not (root / "tasks/index.json").exists()
                and inside(root, "index.json").is_file() and inside(root, "policy.json").is_file()
                and inside(root, "waves").is_dir(), "root.structure", root)
        return {"version": 4, "variant": "ledger", "api": API, "fingerprint": FINGERPRINT}
    state = fields(model.read_text(inside(root, "STATE.md")))
    matches = [key for key, (_, full) in V3.items() if state.get("contract") == "3 sha256:" + full[:12]]
    require(len(matches) == 1, "state.contract", state.get("contract"))
    key = matches[0]
    path, full = V3[key]
    require(sha((SKILL / "references" / path).read_bytes()) == full, "contract.bytes", path)
    require(set(state) == (set(model.STATE_KEYS) - {"backlog"}) | {key}, "state.structure", key)
    protocol = fields(model.read_text(inside(root, "PROTOCOL.md")))
    authority = protocol.get("authority", "").partition(";")[0].strip()
    require(authority == "planning-a-large-project contract " + state["contract"]
            and ("invariants" in protocol) == (key == "backlog")
            and all(k in protocol for k in model.PROTOCOL_KEYS), "protocol.structure", key)
    require(inside(root, "PLAN.md").is_file(), "plan.missing", root)
    rows = read(inside(root, "tasks/index.json"))
    archive = inside(root, model.ARCHIVE_FILE)
    if archive.exists():
        require(key == "backlog", "index.archive", key)
        rows = rows + read(archive)
    require(isinstance(rows, list) and rows, "index.structure", root)
    baselines = []
    for row in rows:
        require(isinstance(row, dict) and not model.index_row_errors(row), "index.structure", row)
        task = inside(root, row["task"])
        require(row["task"].startswith("tasks/") and task.is_file(), "index.task", task)
        has_baseline = "baseline" in model.parse_keys(model.read_text(task))
        baselines.append(has_baseline)
    require(any(baselines) == (key == "backlog"), "task.baseline", key)
    return {"version": 3, "variant": key, "fingerprint": full, "api": API}


def inventory(root):
    root = Path(root).resolve()
    info = probe(root)
    require(info["version"] == 3, "legacy.version", root)
    state = fields(model.read_text(root / "STATE.md"))
    plan = model.read_text(root / "PLAN.md")
    revision = fields(plan)["revision"].split()[0]
    require(state["plan"] == "revision " + revision, "plan.revision", state["plan"])
    phases = plan + ("\n" + model.read_text(root / "phases.md") if (root / "phases.md").exists() else "")
    rows = model.load_all_index(root)
    archive = model.load_archive(root)
    tasks = [slug(r["id"]) for r in rows]
    tables = {"phases": model.table_first_column(phases, "Phases"),
              "requirements": model.table_first_column(plan, "Requirements"), "tasks": tasks}
    for key, ids in tables.items():
        require(len(ids) == len(set(ids)), "legacy.duplicate", key)
    done = {t["id"] for t in rows if t["status"] == "done"}
    first = [r["id"] for r in rows if r["status"] in ("planned", "ready") and set(r["deps"]) <= done]
    review = []
    cursor = model.CURSOR.fullmatch(state["cursor"])
    require(cursor and cursor["task"] in tasks, "state.cursor", state["cursor"])
    if first and cursor["task"] != first[0]:
        review.append({"priority": first, "cursor": cursor["step"], "preferred": state["next"]})
    ownership = []
    for row in rows:
        text = model.read_text(inside(root, row["task"]))
        owns = model.first(model.parse_keys(text), "owns") or ""
        if row["status"] != "done" and owns != "none":
            ownership.append({"task": row["id"], "owns": owns})
    if ownership:
        review.append({"verify_ownership": ownership})
    manifest = snapshot(root)
    counts = {key: len(value) for key, value in tables.items()}
    counts.update(accepted=sum(r["status"] == "done" for r in rows), archived=len(archive),
                  checkpoints=sum(p.startswith("checkpoints/") and p.endswith(".md") for p in manifest),
                  evidence=sum(p.startswith("evidence/") for p in manifest))
    return dict(info, counts=counts, revision=int(revision), state=state, files=manifest, review=review)
