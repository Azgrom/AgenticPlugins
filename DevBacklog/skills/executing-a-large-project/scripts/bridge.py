"""The single binding to the packaged planner, pinned to the 4.0 wire format."""
import base64
import contextlib
import io
from pathlib import Path
import re
import sys

PLANNER = Path(__file__).resolve().parents[2] / "planning-a-large-project" / "scripts"
sys.path.insert(0, str(PLANNER))

import core
import ledger
import ledger_storage
from core import execution, storage, views
from core.model import route
from core.storage import decode, digest, encode, inside, require, sha, side, slug

SCHEMA = "1a39f56a7c16bda2f25ec30ba960cf09aeb536b3f0abd807c9c00e25f31301bb"


def compatible():
    require(Path(core.__file__).resolve().parent == PLANNER / "core"
            and core.API == "4.0" and core.versions()["fingerprint"] == SCHEMA,
            "api.unsupported", "Use the packaged planning API 4.0 and matching schema")


def probe(root):
    compatible()
    require(root.is_dir() and root.name, "root.missing", root)
    info = core.probe(root)
    if info["version"] == 3:
        require(info["variant"] == "ledger" and info["fingerprint"].startswith("28955f36a3dc"),
                "legacy.foreign", "Read only. Use backlog.py resume --backlog PATH or "
                "ledger.py upgrade --ledger PATH --inspect for migration review")
    else:
        require(info["version"] == 4 and info["fingerprint"] == SCHEMA, "root.version", root)
    return info


def legacy(root, args):
    require(args.command in {"resume", "next", "context"}, "legacy.protocol",
            "Use the v3 ledger.py protocol. No v4 writes or automatic upgrade.")
    _, keys = ledger.read_state(root)
    state = {k: v[0] for k, v in keys.items()}
    step = ledger.model.CURSOR.fullmatch(state["cursor"])["step"]
    require(not args.step or args.step == step, "legacy.cursor", step)
    for name in ledger.model.split_list(state["read"]):
        require(inside(root, name).is_file(), "legacy.missing", name)
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        errors = ledger.main(["validate", "--ledger", str(root)])
        errors += ledger.main(["doctor", "--ledger", str(root)])
        if state["code"] != "none":
            identity = ledger_storage.code_identity(Path(ledger.model.code_path(keys)))
            if ledger_storage.code_line(identity).partition(", observed")[0] != state["code"].partition(", observed")[0]:
                print("DRIFT", ledger_storage.code_line(identity))
                errors += 1
    require(not errors, "legacy.reconcile", log.getvalue())
    return {"version": 3, "step": step, "state": state, "diagnostics": log.getvalue(),
            "next": "Read planning-a-large-project/references/ledger-v3.md and STATE read set. "
                    "Use ledger.py --ledger with one writer."}


def diagnostics(tree):
    desc = tree.descriptor
    result = {"profile": desc["profile"], "ledger": str(tree.root)}
    if desc["profile"] == "orphan-worktree":
        git = ledger_storage
        if desc.get("source") == "backlog":
            import backlog_storage as git
        rows = git.doctor(tree.root, desc["profile"], desc["code"], desc["name"])
        errors = [message for kind, message in rows if kind == "ERROR"]
        require(not errors, "storage.doctor", errors)
        if rows:
            result["warnings"] = [message for _, message in rows]
    return result


def active(tree):
    # Read through the planner's claim store. Only the core acquires or releases.
    return execution.claims(side(tree.root))


def replay_step(root):
    """Use the core journal under its lock. Never replay task acceptance or migration."""
    compatible()
    journal = inside(side(root), "publish.json")
    if not journal.exists():
        require(probe(root)["version"] == 4, "legacy.protocol", "No v4 journal")
        return {"recovered": False}
    with storage.locked(root) as meta:
        upgrade = inside(meta, "upgrade.json")
        require(not upgrade.exists() or storage.read(upgrade)["phase"] in ("complete", "rolled-back"),
                "upgrade.pending", "Consult the planner")
        descriptor = inside(root, "ledger.json").read_bytes()
        require(not (root / "STATE.md").exists() and not (root / "tasks/index.json").exists(),
                "root.ambiguous", root)
        data = decode(descriptor)
        require(data.get("version") == 4 and data.get("api") == core.API and data.get("fingerprint") == SCHEMA
                and data["profile"] in ("directory", "orphan-worktree") and slug(data["name"])
                and (data["profile"] == "directory" or data["code"]), "root.version", root)
        changes = {"ledger.json": descriptor}
        parent = None
        for name, old, content in storage.read(journal):
            match = re.fullmatch(r"(waves/([^/]+)/tasks/([^/]+)/steps/([^/]+))/(state\.json|runs/[a-f0-9]{32}\.json)", name)
            require(match and (not parent or parent == match[1]), "publication.scope",
                    "Stop. Planning must inspect this journal before plan.py recover")
            parent = match[1]
            require(route("/".join(match.group(2, 3, 4))) == parent and name not in changes
                    and (name.endswith("/state.json") or old is None), "publication.scope", name)
            changes[name] = base64.b64decode(content, validate=True)
            require(storage.identity(inside(root, name)) in (old, sha(changes[name])),
                    "publication.conflict", name)
        require(parent and parent + "/state.json" in changes, "publication.scope", root)
        core.validate(root, changes)
        return storage.replay(root)


def checked_run(tree, key):
    state = tree.state(key)
    run = state.get("run")
    if not run:
        return None
    data = tree.raw(route(key) + "/runs/" + slug(run) + ".json")
    require(sha(data) == state["evidence"], "evidence.hash", key)
    return core.evidence(tree.root, key, run)
