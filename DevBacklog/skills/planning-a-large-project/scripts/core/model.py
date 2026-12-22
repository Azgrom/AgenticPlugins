"""Ledger layout. IDs are routes, independent of any queue or cached listing."""
from pathlib import Path
import re

from .legacy import FINGERPRINT, probe
from .storage import (API, LIMITS, SKILL, decode, digest, encode, files, inside, relative,
                      require, sha, slug)

KINDS = ("wave", "task", "step")
ROOT_INDEX = {"waves": "waves/*/wave.md", "topics": "research/**", "routes": "routes/*/index.json"}
WAVE_INDEX = {"tasks": "tasks/*/task.md", "steps": "tasks/*/steps/*/step.md"}
TEMPLATES = SKILL / "assets/templates/v4"
STATES = {"planned", "ready", "blocked", "in_progress", "review", "awaiting_acceptance",
          "needs_replan", "suspended", "finished"}


def route(key):
    parts = [slug(s) for s in key.split("/")]
    require(1 <= len(parts) <= 3, "id.depth", key)
    return "/".join(f"{kind}s/{part}" for kind, part in zip(KINDS, parts))


def contract(key):
    return f"{route(key)}/{KINDS[key.count('/')]}.md"


def record(data):
    kind = KINDS[data["id"].count("/")]
    return bounded(kind, b"```json\n" + encode(data) + b"```\n")


def bounded(kind, data):
    require(len(data) <= LIMITS[kind], "size." + kind, len(data))
    return data


def base(name, objective, profile, code, policy, prep="prep/prepare", **more):
    descriptor = dict(version=4, api=API, fingerprint=FINGERPRINT, name=slug(name), profile=profile,
                      code=code, objective=objective, prep=prep, **more)
    return {"ledger.json": bounded("root", encode(descriptor)), "index.json": encode(ROOT_INDEX),
            "policy.json": bounded("research", encode(policy))}


def creation(wave, task, steps):
    changes = {}
    if wave:
        key = wave["id"]
        changes[contract(key)] = record(wave)
        changes[route(key) + "/index.json"] = encode(WAVE_INDEX)
    for item in ([task] if task else []) + steps:
        name = contract(item["id"])
        require(name not in changes, "id.duplicate", name)
        changes[name] = record(item)
    return changes


def routing(domain, links):
    """Stable logical keys. Split each domain into radix pages at 75%, recursively."""
    pages = {}

    def split(prefix, items):
        path = f"routes/{slug(domain)}/{prefix or 'index'}.json"
        body = encode({"links": items})
        if len(body) > LIMITS["domain"] * 3 // 4:
            require(len(items) > 1 and len(prefix) < 64, "index.entry", path)
            buckets = {}
            for key, value in items.items():
                nibble = sha(key.encode())[len(prefix)]
                buckets.setdefault(nibble, {})[key] = value
            body = encode({"pages": {k: split(prefix + k, v) for k, v in buckets.items()}})
        pages[path] = bounded("domain", body)
        return path
    split("", links)
    return pages


def section(text, title):
    if not title:
        return text
    headings = list(re.finditer(r"^(#+) (.+)$", text, re.M))
    matches = [h for h in headings if h[2].strip() == title]
    require(len(matches) == 1, "link.section", title)
    start = matches[0]
    end = next((h.start() for h in headings if h.start() > start.start()
                and len(h[1]) <= len(start[1])), len(text))
    return text[start.start():end].strip()


def check_list(values, key):
    require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)
            and len(values) == len(set(values)), "record.list", key)
    return values


def check_policy(value, where):
    require(set(value) <= {"authorization", "human", "allowed", "constraints", "checks", "docs"}
            and {"authorization", "human", "checks", "constraints"} <= value.keys(),
            "policy.fields", where)
    require(isinstance(value["human"], bool) and isinstance(value.get("allowed", True), bool)
            and isinstance(value["authorization"], str), "policy.invalid", where)
    for name in ("checks", "constraints", "docs"):
        check_list(value.get(name, []), where)


class Tree:
    """One read operation. An overlay validates proposed writes without changing the ledger."""

    def __init__(self, root, changes=None):
        self.root = Path(root).resolve()
        self.changes = changes or {}
        if "ledger.json" not in self.changes:
            require(probe(self.root)["version"] == 4, "root.version", "v4 required")
        self.cache = {}
        self.descriptor = self.json("ledger.json", "root")
        require(self.descriptor.get("version") == 4 and self.descriptor.get("api") == API and
                self.descriptor.get("fingerprint") == FINGERPRINT, "root.version", self.root)
        self.policy = self.json("policy.json", "research")
        check_policy(self.policy, "policy.json")
        self.proofs = {}
        self.scopes = {}
        self.code = None

    def has(self, name):
        return name in self.changes or inside(self.root, name).is_file()

    def raw(self, name):
        if name not in self.cache:
            if name in self.changes:
                self.cache[name] = self.changes[name]
            else:
                path = inside(self.root, name)
                require(path.is_file(), "link.missing", name)
                self.cache[name] = path.read_bytes()
        return self.cache[name]

    def json(self, name, kind=None):
        data = self.raw(name)
        return decode(bounded(kind, data) if kind else data)

    def children(self, parent=""):
        kind = KINDS[parent.count("/") + 1 if parent else 0]
        directory = (route(parent) + "/" if parent else "") + kind + "s"
        path = inside(self.root, directory)
        names = {p.name for p in path.iterdir()} if path.is_dir() else set()
        names.update(n[len(directory) + 1:].split("/")[0] for n in self.changes
                     if n.startswith(directory + "/"))
        return [(parent + "/" if parent else "") + slug(n) for n in sorted(names)]

    def get(self, key):
        kind = KINDS[key.count("/")] if key.count("/") <= 2 else ""
        data = bounded(kind, self.raw(contract(key)))
        require(data.startswith(b"```json\n") and data.endswith(b"```\n"), "record.format", key)
        obj = decode(data[8:-4])
        require(obj["id"] == key and obj["title"].strip(), "record.identity", key)
        if "policy" in obj:
            check_policy(obj["policy"], key)
        for name in ("checks", "docs", "research", "obligations"):
            check_list(obj.get(name, []), key)
        check_list(obj["aliases"], key)
        return obj

    def state(self, step):
        name = route(step) + "/state.json"
        if not self.has(name):
            return {"status": "planned", "run": None}
        state = self.json(name, "state")
        require(state["status"] in STATES, "state.status", step)
        return state

    def lookup(self, domain, key):
        """Resolve a stable logical route by following only its hash prefix."""
        name = f"routes/{slug(domain)}/index.json"
        for nibble in sha(key.encode()):
            page = self.json(name, "domain")
            if "links" in page:
                require(key in page["links"], "route.missing", key)
                return relative(page["links"][key])
            require(nibble in page["pages"], "route.missing", key)
            name = page["pages"][nibble]
        require(False, "route.cycle", key)

    def topic(self, link):
        name, _, heading = link.partition("#")
        if name.startswith("@"):
            domain, _, key = name[1:].partition("/")
            name = self.lookup(domain, key)
        if name.startswith("research/"):
            require(not self.has("history/retired/" + name + ".json"), "topic.retired", name)
        relative(name)
        return section(self.raw(name).decode(), heading)

    def checkpoint(self, task):
        name = route(task) + "/checkpoint.json"
        return self.json(name, "checkpoint") if self.has(name) else None

    def receipt(self, task):
        name = route(task) + "/receipt.json"
        if not self.has(name):
            return None
        receipt = self.json(name)
        require(receipt["task"] == task and receipt["hash"] == digest(
            {k: v for k, v in receipt.items() if k != "hash"}), "receipt.hash", task)
        require(receipt["proof"] == digest(self.checkpoint(task)), "receipt.proof", task)
        return receipt

    def walk(self):
        for wave in self.children():
            yield wave
            for task in self.children(wave):
                yield task
                if not self.receipt(task):
                    yield from self.children(task)

    def aliases(self):
        result = {}
        for key in self.walk():
            obj = self.get(key)
            for alias in [key] + obj["aliases"]:
                require(alias not in result, "alias.duplicate", alias)
                result[alias] = key
            if key.count("/") == 1 and (receipt := self.receipt(key)):
                for step, aliases in receipt["steps"].items():
                    for alias in [step] + aliases:
                        require(alias not in result, "alias.duplicate", alias)
                        result[alias] = step
        return result

    def resolve(self, key):
        if self.has(contract(key)):
            return key
        mapping = self.aliases()
        require(key in mapping, "id.missing", key)
        return mapping[key]

    def names(self):
        return (set(files(self.root)) if self.root.exists() else set()) | self.changes.keys()
