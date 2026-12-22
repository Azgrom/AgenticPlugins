"""Small independent v3 wire fixtures and public API helpers for sibling clients."""
from pathlib import Path
import json
import sys

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import core

POLICY = {"authorization": "Test fixture only", "human": False, "checks": ["unit"],
          "constraints": ["Preserve data"]}
RUN = {"command": "unit", "inputs": "tree-1", "outputs": "tree-2", "counts": {"ok": 1},
       "exit": 0, "log_sha256": "1" * 64}


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")


def legacy(root, variant="ledger", archive=False):
    original = variant == "ledger"
    stamp = "3 sha256:" + ("28955f36a3dc" if original else "85d37a7b64ec")
    put(root, "STATE.md", f"""contract: {stamp}
{variant}: demo — Verify
lifecycle: executing
storage: directory {root}
code: none
plan: revision 2
cursor: P0 / B-01 / B-01.1 — planned
accepted: checkpoints/A-01.md
recovery: none
pending: scope review
operations: job 7
next: B-01.1
read: PROTOCOL.md, tasks/B-01.md
""")
    put(root, "PROTOCOL.md", f"""authority: planning-a-large-project contract {stamp}
storage: directory {root}
authorization: study only
delivery: user
stop classes:
- boundary: task → continue
check profiles:
- unit: tests
session: stop
""" + ("" if original else "invariants: preserve source\n"))
    put(root, "PLAN.md", """outcome: Verify
revision: 2
## Requirements
| ID | Goal |
| --- | --- |
| R1 | Study |
## Phases
| Phase | Goal |
| --- | --- |
| P0 | Verify |
""")
    rows = []
    for key, done in (("A-01", True), ("B-01", False)):
        path = f"tasks/{key}.md"
        baseline = "" if original else "baseline: none\n"
        put(root, path, f"""outcome: test
requirements: R1
{baseline}entry: none
owns: src/
checks: unit
exit: checkpoint
## Steps
- [{'x' if done else ' '}] {key}.1 Check
  the inputs
- [{'X' if done else ' '}] {key}.2 Review
## Record
observed data
""")
        rows.append(dict(id=key, phase="P0", title="Study", task=path, deps=[] if done else ["A-01"],
                         project="client", status="done" if done else "planned",
                         checkpoint="checkpoints/A-01.md" if done else None, successor="B-01" if done else None))
    put(root, "tasks/index.json", rows[1:] if archive else rows)
    if archive:
        put(root, "tasks/archive.json", rows[:1])
    put(root, "checkpoints/A-01.md", """kind: accepted
task: A-01 / A-01.2
artifact: evidence/tests.csv
acceptance: policy boundary
next: B-01
""")
    put(root, "evidence/tests.csv", "project,file,basis,verified_by\nclient,t.py,read,reviewer\nother,o.py,script,tool\n")
    return root


def bundle(name="audio", **extra):
    key = name + "/study"
    return dict(wave=core.wave(name, "Study " + name, requirements={name + ".scope": "confirm inputs"}),
                task=core.task(key, "Check inputs", baseline="none", checks=["unit"],
                               covers=[name + ".scope"], **extra),
                steps=[core.step(key + "/read", "Read inputs", owns=["src/" + name])])


def finish(root, key):
    ver = core.context(root, key)["version"]
    entry = core.claim(root, key, "fixture", ver)
    result = core.checked_write(root, key, entry["token"], ver, {"status": "finished"}, evidence=RUN)
    core.release(root, key, token=entry["token"])
    return result


def accept(root, key, approval="policy boundary"):
    return core.accept(root, key, core.inspect(root, key)["version"], approval, "Checks and delivery reviewed")


def fresh(root):
    core.init(root, "demo", "Verify outputs", POLICY)
    for _ in range(5):
        finish(root, core.next_step(root)["step"])
    accept(root, "prep/prepare")
    return root
