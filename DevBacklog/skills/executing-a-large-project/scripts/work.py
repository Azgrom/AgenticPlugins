"""Claimed progress, check execution and step review. Every write goes through core."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from bridge import (active, checked_run, core, digest, encode, require, sha, slug, views)
from brief import artifacts, config, describe, fresh, gate


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(value):
    # Never serialize caller-supplied credential fields, environment or raw logs.
    require(not re.search(r"(?i)(?:\b(?:password|token|secret|api[_-]?key|authorization)\b"
                          r"[\s\\\"']*[:=]|\bbearer\s+\S+|://\S+:\S+@|-----BEGIN .*PRIVATE KEY)",
                          encode(value).decode()), "record.secret", "Remove credentials from the record")


def fields(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional),
            "record.fields", "Required fields " + ", ".join(required))
    for key in required:
        require(isinstance(obj[key], str) and obj[key].strip(), "record.empty", key)


def profiles(brief):
    """Require an independent literal allowlist before executing anything from a ledger."""
    configured = config(brief).get("profiles", {})
    require(isinstance(configured, dict) and "validate" not in configured, "check.profiles", "validate is built in")
    result = {}
    for name in brief["policy"]["checks"]:
        if name == "validate":
            continue
        command = configured.get(name)
        require(isinstance(command, list) and command and all(isinstance(v, str) and v for v in command)
                and Path(command[0]).is_absolute(), "check.unconfigured", name)
        clean(command)
        result[name] = command
    return result


def checks(root, brief, allowed):
    results = []
    workspace = brief["code"]["path"] if brief["code"] else config(brief).get("workspace")
    for name in brief["policy"]["checks"]:
        if name == "validate":
            command = ["core.validate"]
            log = encode(core.validate(root))
            code, checksum = 0, sha(log)
        else:
            command = allowed[name]
            require(workspace, "check.workspace", name)
            env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "SystemRoot") if k in os.environ}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            with tempfile.TemporaryFile() as stream:
                try:
                    result = subprocess.run(command, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                                            stdout=stream, stderr=subprocess.STDOUT)
                    code = result.returncode
                except OSError as exc:
                    stream.write(str(exc).encode())
                    code = 127
                stream.seek(0)
                h = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    h.update(block)
                checksum = h.hexdigest()
        results.append(dict(profile=name, command=command, exit=code, log_sha256=checksum))
        if code:
            break
    return {"command": [r["command"] for r in results], "results": results, "exit": code,
            "log_sha256": digest([r["log_sha256"] for r in results]),
            "counts": {"passed": sum(r["exit"] == 0 for r in results), "failed": int(code != 0),
                       "skipped": len(brief["policy"]["checks"]) - len(results)}}


def verify(tree, key, item, expected_kind, brief):
    require(item and item.get("kind") == expected_kind and not item["exit"]
            and item["work"] == views.work_version(tree, key)
            and fresh(item, artifacts(tree.root, brief), brief["code"]), "evidence.stale", key)
    require([r["profile"] for r in item["results"]] == brief["policy"]["checks"]
            and all(r["exit"] == 0 for r in item["results"]), "checks.failed", key)
    # Verify the immutable chain back to the actual check, including its review.
    if expected_kind != "check":
        prior = core.evidence(tree.root, key, item["previous"])
        require(digest(prior) == item["previous_hash"]
                and all(item[k] == prior[k] for k in ("results", "inputs", "outputs", "log_sha256", "counts")),
                "evidence.chain", key)
        verify(tree, key, prior, "review" if expected_kind == "complete" else "check", brief)


class Progress:
    def __init__(self, root, args, data):
        self.root = root
        self.args = args
        self.session = slug(args.session)
        self.data = dict(data)
        self.token = self.data.pop("token", "")
        require(isinstance(self.token, str) and (not self.token or self.token.encode() not in encode(self.data)),
                "record.secret", "Never copy the claim credential into progress")
        clean(self.data)
        self.refresh(args.expected)

    def refresh(self, expected):
        self.tree = core.Tree(self.root)
        self.brief, self.version = describe(self.root, self.args.step, self.session)
        self.key = self.brief["step"]
        self.state = {k: v for k, v in self.brief["state"].items() if k not in ("run", "evidence", "legacy")}
        self.item = checked_run(self.tree, self.key)
        require(self.brief["version"] == expected, "write.stale", self.key)

    def authorize(self):
        entry = active(self.tree).get(self.key)
        require(entry and entry["owner"] == self.session and entry["expires"] > time.time()
                and self.token and sha(self.token.encode()) == entry["token"], "claim.expired", self.key)
        require(not self.brief["blockers"], "needs_replan" if self.brief["phase"] == "needs_replan"
                else "write.blocked", self.brief["blockers"])

    def publish(self, phase, *, evidence=None, detail=None):
        self.authorize()
        b = self.brief
        require(artifacts(self.root, b) == b["artifacts"], "artifact.stale", self.key)
        state = dict(self.state, session=self.session, phase=phase,
                     status="finished" if phase == "finished" else "in_progress")
        run = {"kind": self.args.command, "observed": now(), "inputs": b["artifacts"]["inputs"],
               "outputs": b["artifacts"]["outputs"], "detail": detail or {}}
        if self.item:
            run.update(previous=self.item["run"], previous_hash=digest(self.item))
        if evidence:
            run.update({k: evidence[k] for k in ("results", "command", "exit", "counts", "log_sha256")})
        else:
            run.update(command=["execute.py", self.args.command], exit=0, counts={"records": 1},
                       log_sha256=digest(run["detail"]), kind="progress")
        require(len(encode(run)) <= 3200, "record.size", "Split optional material into maintained topics")
        result = core.checked_write(self.root, self.key, self.token, self.version, state, evidence=run)
        return {"step": self.key, "phase": phase, "version": digest([result["version"], b["artifacts"]]),
                "run": result["run"]}

    def run(self):
        command, b, data = self.args.command, self.brief, self.data
        if command == "claim":
            require(not data and not self.token, "claim.data", self.key)
            require(not b["blockers"], "claim.conflict" if any("held by" in s or "claimed by" in s
                    for s in b["blockers"]) else "claim.ineligible", b["blockers"])
            entry = core.claim(self.root, self.key, self.session, self.version, ttl=self.args.ttl)
            return dict(entry, version=b["version"], recovery_only=b.get("recovery_only", False))
        self.authorize()
        if command == "suspend":
            require(self.state["status"] == "in_progress" and self.state.get("session") == self.session,
                    "start.required", "Start or reconcile this step first")
            fields(data, ["next"])
            self.state["next"] = data["next"]
            result = self.publish("suspended", detail=data)
            core.release(self.root, self.key, token=self.token)
            return result
        if command == "recover":
            return self.reconcile()
        require(not self.state.get("operation") or command == "record", "operation.unknown",
                "Observe the job and reconcile actual effects. Do not retry.")
        if command == "start":
            require(self.state["status"] in ("planned", "ready") or b["recheck"],
                    "start.interrupted", "Use recover")
            fields(data, ["entry"])
            return self.publish("working", detail=data)
        require(self.state["status"] == "in_progress" and self.state.get("session") == self.session
                and self.state.get("phase") != "suspended", "start.required", "Use start or recover")
        if command == "record":
            return self.record()
        if command == "check":
            return self.check()
        if command == "review":
            return self.review()
        require(command == "complete" and not data and self.state["phase"] == "reviewed",
                "review.required", self.key)
        verify(self.tree, self.key, self.item, "review", b)
        result = self.publish("finished", evidence=self.item, detail=self.item["detail"])
        core.release(self.root, self.key, token=self.token)
        tree = core.Tree(self.root)
        task = self.key.rsplit("/", 1)[0]
        return dict(result, task=task, task_version=core.task_version(tree, task), boundary=gate(tree, task))

    def record(self):
        data = self.data
        operation = self.state.get("operation")
        if operation:
            require(operation.get("kind") != "check", "check.interrupted", "Use recover")
            fields(data, ["job", "log", "observation"])
            if "job" in operation:
                require(operation["job"] == data["job"] and operation["log"] == data["log"],
                        "operation.identity", self.key)
            operation.update(data, observed=now())
        elif "intent" in data:
            fields(data, ["intent", "inputs", "destination", "repeat", "signal", "first_check"])
            self.state["operation"] = dict(data, observed=now(), observation="intent only")
        else:
            fields(data, ["note"], ["stop"])
            if "stop" in data:
                fields(data, ["note", "stop"])
                self.state["stop"] = data["stop"]
            self.state["note"] = data["note"]
        return self.publish("working", detail=data)

    def reconcile(self):
        require(self.state["status"] == "in_progress", "recovery.status", self.key)
        op = self.state.get("operation")
        fields(self.data, ["observation", "signal", "effect"] if op else ["observation"])
        if op:
            require(self.data["signal"] == op["signal"] and self.data["effect"] in ("verified", "no effect"),
                    "operation.unknown", "Verify the completion signal and actual effects")
            self.state.pop("operation")
        self.state.pop("next", None)
        self.state["note"] = self.data["observation"]
        return self.publish("working", detail=dict(self.data, operation=op))

    def check(self):
        b = self.brief
        allowed = profiles(b)
        require(not allowed or b["code"] or config(b).get("workspace"), "check.workspace", self.key)
        require(self.data == ({"allow": allowed} if allowed else {}), "check.authorization",
                "Supply only the separately authorized literal profile map as allow")
        require(not b["artifacts"]["missing"], "artifact.missing", b["artifacts"]["missing"])
        self.state["operation"] = dict(kind="check", intent=b["policy"]["checks"],
            inputs=b["artifacts"]["inputs"], destination="step runs", repeat="inspect effects first",
            signal="all check processes exited", first_check="Inspect processes and artifacts", observed=now())
        pending = self.publish("checking", detail=self.state["operation"])
        self.refresh(pending["version"])
        self.authorize()
        evidence = checks(self.root, b, allowed)
        self.refresh(pending["version"])
        self.state.pop("operation")
        if evidence["exit"]:
            failed = evidence["results"][-1]
            self.state["failure"] = {"profile": failed["profile"], "exit": failed["exit"],
                                     "log_sha256": failed["log_sha256"]}
        else:
            self.state.pop("failure", None)
        result = self.publish("review" if evidence["exit"] else "checked", evidence=evidence)
        return dict(result, exit=evidence["exit"], counts=evidence["counts"], results=evidence["results"])

    def review(self):
        data = self.data
        fields(data, ["outcome", "invariants", "regressions", "delivery", "successor", "decision"], ["stop"])
        require(data["decision"] in ("pass", "revise"), "review.decision", self.key)
        if "stop" in data:
            require(isinstance(data["stop"], str) and data["stop"].strip(), "review.stop", self.key)
            self.state["stop"] = data["stop"]
        verify(self.tree, self.key, self.item, "check", self.brief)
        if data["decision"] == "revise":
            self.state["finding"] = data["outcome"]
        else:
            self.state.pop("finding", None)
        return self.publish("reviewed" if data["decision"] == "pass" else "review", evidence=self.item, detail=data)
