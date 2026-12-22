"""Conservative semantic three-way audit. Never stage, checkout or move a ref."""
import io
from pathlib import Path
import subprocess
import tempfile

import ledger_storage as git
from .model import Tree
from .storage import relative, require
from .validation import validate


def tree_at(root, revision):
    entries = git.git_bytes(root, "ls-tree", "-rz", revision, "--", ".")
    objects = []
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755"), "merge.type", name)
        objects.append((relative(name.decode()), oid))
    data = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"],
                          input=b"".join(oid + b"\n" for _, oid in objects),
                          stdout=subprocess.PIPE, check=True)
    stream = io.BytesIO(data.stdout)
    result = {}
    for name, oid in objects:
        header = stream.readline().split()
        require(header[:2] == [oid, b"blob"], "merge.object", name)
        result[name] = stream.read(int(header[2]))
        require(stream.read(1) == b"\n", "merge.object", name)
    return result


def check_merge(root, destination, expected_tip, incoming, *, candidate=None):
    root = Path(root).resolve()
    git.require_git_version()

    def commit(name):
        return git.git(root, "rev-parse", "--verify", "--end-of-options", name + "^{commit}").stdout.strip()

    require(commit(destination) == expected_tip, "merge.stale", destination)
    other = commit(incoming)
    base = git.git(root, "merge-base", "--all", expected_tip, other).stdout.splitlines()
    require(len(base) == 1, "merge.base", base)
    with tempfile.TemporaryDirectory() as tmp:
        trees = [tree_at(root, rev) for rev in (base[0], expected_tip, other)]
        ancestor, left, right = trees
        aliases = []
        for changes in trees:
            validate(tmp, changes)
            aliases.append(Tree(tmp, changes).aliases())
        original, a, b = aliases
        duplicate = (a.keys() & b.keys()) - original.keys()
        require(not duplicate, "merge.duplicate", sorted(duplicate))
        merged = tree_at(root, commit(candidate)) if candidate else None
        location = tmp if candidate else root
        validate(location, merged)
        view = Tree(location, merged)
        for path in ancestor.keys() | left.keys() | right.keys():
            old, first, second = [tree.get(path) for tree in trees]
            require(first is not None or old is None, "merge.lost", path)
            require(second is not None or old is None, "merge.lost", path)
            if first != old and second != old:
                require(old is not None and first == second, "merge.conflict", path)
            expected = first if first != old else second
            require(view.has(path) and view.raw(path) == expected, "merge.lost", path)
            if old and (path.endswith(("/checkpoint.json", "/receipt.json")) or "/runs/" in path
                        or path.startswith("history/")):
                require(expected == old, "merge.immutable", path)
        require(commit(destination) == expected_tip, "merge.stale", destination)
        return {"valid": True, "destination": expected_tip, "incoming": other, "base": base[0]}
