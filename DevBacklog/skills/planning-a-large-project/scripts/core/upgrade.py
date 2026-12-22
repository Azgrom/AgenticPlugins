"""Explicit, journaled migration. Never move .git, commit or discard a source."""
from pathlib import Path
import os
import uuid

from .convert import HISTORY, project, audit
from .model import Tree
from .legacy import inventory, probe
from .storage import (atomic, digest, encode, inside, locked, read, require, sha, side,
                      snapshot, slug)
from .validation import validate

MIGRATIONS = {3: (4, project)}


def manifest(info, output):
    return {name: [sha(data), info["files"][name[len(HISTORY):]][1] if name.startswith(HISTORY)
                   else 0o600] for name, data in output.items()}


def roots(root):
    return sorted(p.name for p in root.iterdir() if p.name != ".git")


def verify_projection(root):
    validate(root)
    history = root / HISTORY
    info = inventory(history)
    require(info == read(root / "history/manifest.json"), "upgrade.history", root)
    audit(history, Tree(root), info)
    output = project(history, info)
    expected = manifest(info, output)
    require(snapshot(root) == expected, "upgrade.difference", "projection or file modes changed")
    return {"verified": True, "counts": info["counts"], "source": digest(info["files"]),
            "differences": [], "permission_expansions": []}


def upgrade(root, *, inspect=False, dry_run=False, to=None, verify=False, resume=False,
            rollback=False, review=None, interrupt=None):
    root = Path(root).resolve()
    journal = side(root) / "upgrade.json"
    if verify:
        return verify_projection(root)
    if not (resume or rollback):
        info = probe(root)
        if info["version"] == 4:
            return dict(info, changed=False)
        info = inventory(root)
        source = digest(info["files"])
        if inspect:
            return dict(info, source=source)
        target, converter = MIGRATIONS[info["version"]]
        output = converter(root, info)
        expected = manifest(info, output)
        if dry_run:
            return {"source": source, "to": target, "counts": info["counts"], "review": info["review"],
                    "revision": info["revision"], "latest": info["state"]["accepted"],
                    "cursor": info["state"]["cursor"], "files": len(output),
                    "differences": [], "permission_expansions": []}
        require(to == target, "upgrade.explicit", "specify --inspect, --dry-run or --to 4")
        require((not info["review"] and not review) or review == source,
                "upgrade.review", "review --dry-run then supply --review SOURCE")
    with locked(root) as meta:
        require(not (meta / "publish.json").exists(), "publication.pending", root)
        require(not (meta / "claims.json").exists() or not read(meta / "claims.json"), "claim.active", root)
        if resume or rollback:
            require(journal.exists(), "upgrade.journal", root)
            record = read(journal)
        else:
            require(snapshot(root) == info["files"], "upgrade.stale", root)
            require(not journal.exists() or read(journal)["phase"] == "rolled-back", "upgrade.pending", root)
            record = {"phase": "building", "id": uuid.uuid4().hex, "source": info["files"],
                      "originals": roots(root), "target": expected,
                      "additions": sorted({n.split("/")[0] for n in output})}
            atomic(journal, encode(record))
            if interrupt:
                interrupt("building")
        return transition(root, journal, record, rollback, interrupt)


def check_pair(left, right, entries, expected, *, unrelated=False):
    """A crash may leave any prefix of top-level renames on the other side."""
    for name in entries:
        require(inside(left, name).exists() != inside(right, name).exists(), "upgrade.conflict", name)
    left_files = snapshot(left)
    if unrelated:
        left_files = {k: v for k, v in left_files.items() if k.split("/")[0] in entries}
    require((left_files | snapshot(right)) == expected, "upgrade.stale", left)


def transition(root, journal, j, rollback, interrupt):
    work = inside(journal.parent, slug(j["id"]))
    stage, before = inside(work, "stage"), inside(work, "before")
    stage.mkdir(parents=True, exist_ok=True)
    before.mkdir(parents=True, exist_ok=True)

    def phase(value):
        j["phase"] = value
        atomic(journal, encode(j))
        if interrupt:
            interrupt(value)

    def transfer(src, dst, entries):
        for name in entries:
            path = inside(src, name)
            if path.exists():
                target = inside(dst, name)
                require(not target.exists(), "upgrade.conflict", target)
                os.rename(path, target)
                if interrupt:
                    interrupt("move:" + name)

    if j["phase"] == "rolled-back":
        return {"phase": j["phase"]}
    if rollback and j["phase"] == "complete":
        # Leave the published ledger usable when a later edit prevents rollback.
        require(snapshot(before) == j["source"], "upgrade.backup", before)
        check_pair(root, stage, j["additions"], j["target"], unrelated=True)
        require(not (set(roots(root)) - set(j["additions"])) & set(j["originals"]),
                "upgrade.conflict", "later edits overlap original paths")
    if rollback and j["phase"] not in ("withdrawing", "restoring"):
        if j["phase"] in ("building", "staged"):
            phase("rolled-back")
        elif j["phase"] in ("saving", "saved"):
            phase("restoring")
        else:
            phase("withdrawing")
    if j["phase"] == "withdrawing":
        require(snapshot(before) == j["source"], "upgrade.backup", before)
        check_pair(root, stage, j["additions"], j["target"], unrelated=True)
        require(not (set(roots(root)) - set(j["additions"])) & set(j["originals"]),
                "upgrade.conflict", "later edits overlap original paths")
        transfer(root, stage, j["additions"])
        phase("restoring")
    if j["phase"] == "restoring":
        check_pair(root, before, j["originals"], j["source"], unrelated=True)
        transfer(before, root, j["originals"])
        phase("rolled-back")
    if j["phase"] == "building":
        require(snapshot(root) == j["source"], "upgrade.stale", root)
        # Use a private copy for deterministic regeneration, including after interruption.
        source = inside(work, "source")
        source.mkdir(exist_ok=True)
        for name, (value, mode) in j["source"].items():
            dst = inside(source, name)
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                atomic(dst, inside(root, name).read_bytes())
                dst.chmod(mode)
        info = inventory(source)
        require(info["files"] == j["source"], "upgrade.stale", source)
        output = project(source, info)
        require(manifest(info, output) == j["target"], "upgrade.projection", root)
        for name, data in output.items():
            target = inside(stage, name)
            if target.exists():
                require(target.read_bytes() == data, "upgrade.conflict", name)
            else:
                atomic(target, data)
            target.chmod(j["target"][name][1])
        verify_projection(stage)
        phase("staged")
    if j["phase"] == "staged":
        require(snapshot(root) == j["source"] and roots(root) == j["originals"], "upgrade.stale", root)
        require(snapshot(stage) == j["target"], "upgrade.stale", stage)
        phase("saving")
    if j["phase"] == "saving":
        check_pair(root, before, j["originals"], j["source"])
        transfer(root, before, j["originals"])
        phase("saved")
    if j["phase"] == "saved":
        require(snapshot(before) == j["source"] and not roots(root), "upgrade.stale", root)
        phase("installing")
    if j["phase"] == "installing":
        check_pair(root, stage, j["additions"], j["target"])
        transfer(stage, root, j["additions"])
        phase("installed")
    if j["phase"] == "installed":
        require(snapshot(root) == j["target"] and snapshot(before) == j["source"], "upgrade.stale", root)
        phase("complete")
    return {"phase": j["phase"], "source": digest(j["source"])}
