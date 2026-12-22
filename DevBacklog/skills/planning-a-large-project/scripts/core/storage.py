"""Shared wire format, safe relative paths and recoverable local publication."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

SKILL = Path(__file__).resolve().parents[2]
API = "4.0"
LIMITS = {"root": 2048, "index": 2048, "domain": 4096, "wave": 4096, "task": 4096,
          "step": 2048, "state": 1024, "checkpoint": 4096, "research": 8192}
BUDGET = {"context": 6144, "delta": 1024, "next": 1024, "topic": 4096}


class Error(ValueError):
    def __init__(self, rule, detail):
        self.rule = rule
        self.detail = str(detail)
        super().__init__(f"{rule}: {detail}")


def require(ok, rule, detail):
    if not ok:
        raise Error(rule, detail)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode()


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, "json.duplicate", key)
        result[key] = value
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique)


def read(path):
    return decode(path.read_bytes())


def digest(value):
    return sha(encode(value))


def slug(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,89}", value),
            "id.invalid", value)
    return value


def relative(value):
    require(isinstance(value, str) and value and not value.startswith("/") and "\\" not in value
            and not Path(value).drive and not set(value.split("/")) & {"", ".", "..", ".git"} and "\x00" not in value,
            "path.unsafe", value)
    return value


def inside(root, name):
    path = root
    for part in relative(name).split("/"):
        path = path / part
        require(not path.is_symlink(), "path.symlink", name)
    return path


def files(root):
    for base, dirs, names in os.walk(root, onerror=raise_error):
        if Path(base) == root and ".git" in dirs:
            dirs.remove(".git")
        for name in dirs + names:
            p = Path(base) / name
            require(not p.is_symlink(), "path.symlink", p)
        for name in names:
            p = Path(base) / name
            if p != root / ".git":
                require(p.is_file(), "path.special", p)
                yield p.relative_to(root).as_posix()


def raise_error(exc):
    raise exc


def snapshot(root):
    return {name: [sha((root / name).read_bytes()), (root / name).stat().st_mode & 0o777]
            for name in sorted(files(root))}


def side(root):
    path = root.with_name("." + root.name + ".devbacklog")
    require(not path.is_symlink(), "path.symlink", path)
    return path


def ready(root):
    meta = side(root)
    require(not (meta / "publish.json").exists(), "publication.pending", "run plan.py recover")
    journal = meta / "upgrade.json"
    if journal.exists():
        require(read(journal)["phase"] in ("complete", "rolled-back"), "upgrade.pending",
                "use ledger.py upgrade --resume or --rollback")


@contextlib.contextmanager
def locked(root):
    """Serialize cooperating local writers, including both v3 entry points."""
    meta = side(root)
    meta.mkdir(mode=0o700, exist_ok=True)
    ignore = inside(meta, ".gitignore")
    if not ignore.exists():
        atomic(ignore, b"*\n")
    with inside(meta, "lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield meta


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(fd)
    os.replace(name, path)


def identity(path):
    return sha(path.read_bytes()) if path.exists() else None


def recover(root, *, interrupt=None):
    """Finish an interrupted publication. Each entry must still be old or already new."""
    root = Path(root).resolve()
    with locked(root):
        return replay(root, interrupt)


def replay(root, interrupt=None):
    journal = side(root) / "publish.json"
    if not journal.exists():
        return {"recovered": False}
    entries = read(journal)
    for name, old, content in entries:
        target = inside(root, name)
        data = base64.b64decode(content)
        if identity(target) == sha(data):
            continue
        require(identity(target) == old, "publication.conflict", name)
        atomic(target, data)
        if interrupt:
            interrupt(name)
    journal.unlink()
    return {"recovered": True}


def publish(root, changes, *, replace=(), interrupt=None):
    """Caller holds the lock and has checked versions. Append only by default."""
    ready(root)
    entries = []
    for name, data in changes.items():
        old = identity(inside(root, name))
        require(old is None or name in replace, "write.immutable", name)
        entries.append([name, old, base64.b64encode(data).decode()])
    atomic(side(root) / "publish.json", encode(entries))
    if interrupt:
        interrupt("journal")
    replay(root, interrupt)
