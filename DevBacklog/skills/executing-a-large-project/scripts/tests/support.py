"""Exercise the published package in isolated directories."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import execute
from bridge import PLANNER, core, encode, storage
sys.path.insert(0, str(PLANNER / "tests"))
from fixtures_v4 import POLICY, bundle, fresh, legacy, put

REVIEW = dict(outcome="Compared all outputs", invariants="Preserved sources", decision="pass",
              delivery="Available locally", successor="Can read inventory", regressions="None observed")
BOUNDARY = dict(delivery="Confirmed", reviewer="owner", successor="Verified entry", invariants="Checked")
TASK = "audio/study"
STEP = TASK + "/read"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.root = self.parent / "plan"
        self.workspace = self.parent / "work"
        self.workspace.mkdir()
        put(self.workspace, "in", "input")
        put(self.workspace, "out", "output")
        self.profiles = {"unit": [sys.executable, "-B", "-c", "print('ok')"]}

    def setup_plan(self, *, more=(), **extra):
        fresh(self.root)
        item = bundle(**extra)
        item["steps"][0].update(owns=["out"], execution=dict(
            workspace=str(self.workspace), profiles=self.profiles, inputs=["in"], receipt="sha256"))
        item["steps"].extend(more)
        core.add(self.root, **item)

    def call(self, command, *args, data=None, root=None):
        params = [command, "--ledger", str(root or self.root), *map(str, args)]
        if data is not None:
            params.extend(["--data", "-"])
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(encode(data)))):
            return execute.run(execute.parser().parse_args(params))

    def cli(self, command, *args, data=None, rc=0):
        result = subprocess.run([sys.executable, "-B", HERE / "execute.py", command, "--ledger", self.root,
                                 *args, *(["--data", "-"] if data is not None else [])],
                                input=encode(data), capture_output=True)
        self.assertEqual(result.returncode, rc, result.stderr or result.stdout)
        return json.loads(result.stderr if rc == 2 else result.stdout)

    def resume(self, step=STEP, session="a"):
        return self.call("resume", "--session", session, "--step", step)

    def act(self, action, data=None, step=STEP, session="a", version=None, **flags):
        version = version or self.resume(step, session)["version"]
        args = ["--session", session, "--step", step, "--expected", version]
        for k, v in flags.items():
            args.extend(["--" + k, v])
        return self.call(action, *args, data=data)

    def start(self, step=STEP, session="a"):
        claim = self.act("claim", step=step, session=session)
        token = claim["token"]
        self.act("start", dict(token=token, entry="Verified live prerequisites"), step, session)
        return token

    def finish(self, token=None, **extra):
        token = token or self.start()
        self.act("check", dict(token=token, allow=self.profiles))
        self.act("review", dict(REVIEW, token=token, **extra))
        return self.act("complete", dict(token=token))

    def accept(self, result, **extra):
        return self.call("complete", "--task", TASK, "--session", "owner",
                         "--expected", result["task_version"], data=dict(BOUNDARY, **extra))
