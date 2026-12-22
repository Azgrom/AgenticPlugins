"""Compatibility, source equivalence, interruption and rollback."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fixtures_v4 import SCRIPTS, core, legacy, put
from core.storage import read, snapshot, side


class Crash(Exception):
    pass


def stop_at(boundary):
    def interrupt(label):
        if label == boundary:
            raise Crash()
    return interrupt


def cli(cmd, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / cmd), *map(str, args)],
                          text=True, capture_output=True)


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.root = self.parent / "data"

    def apply(self, root):
        preview = core.upgrade(root, dry_run=True)
        return core.upgrade(root, to=4, review=preview["source"])

    def test_original_bytes_and_read_only_variants(self):
        for key, file, short in (("ledger", "ledger-v3.md", "28955f36a3dc"),
                                 ("backlog", "contract.md", "85d37a7b64ec")):
            data = (SCRIPTS.parent / "references" / file).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest()[:12], short)
            for archive in ([False] if key == "ledger" else [False, True]):
                root = legacy(self.parent / (key + str(archive)), key, archive)
                before = snapshot(root)
                self.assertEqual(core.probe(root)["variant"], key)
                info = core.inventory(root)
                self.assertEqual(info["files"], core.upgrade(root, inspect=True)["files"])
                self.assertEqual(info["counts"]["archived"], int(archive))
                self.assertEqual(info["files"], before)
                self.assertEqual(core.upgrade(root, dry_run=True)["counts"]["accepted"], 1)
                self.assertEqual(snapshot(root), before)
                self.assertFalse(side(root).exists())
                self.apply(root)
                self.assertEqual(core.upgrade(root, verify=True)["differences"], [])
                self.assertEqual(core.probe(root)["version"], 4)
                self.assertEqual(snapshot(root / "history/v3"), before)
                self.assertEqual(core.Tree(root).resolve("B-01.1"), "v3-P0/B-01/s1")
                self.assertTrue(core.proof(core.Tree(root), "v3-P0/A-01"))
                self.assertEqual(core.Tree(root).state("v3-P0/B-01/s1")["operations"], "job 7")
                self.assertFalse(core.context(root, "B-01.1")["eligible"])
                self.assertFalse(core.upgrade(root, to=4)["changed"])
                core.upgrade(root, rollback=True)
                self.assertEqual(snapshot(root), before)

    def test_unknown_forks_never_write(self):
        for i, (file, old, new) in enumerate([
            ("STATE.md", "28955f36a3dc", "000000000000"), ("STATE.md", "ledger:", "backlog:"),
            ("PROTOCOL.md", "28955f36a3dc", "85d37a7b64ec"), ("STATE.md", "3 sha", "5 sha"),
            ("tasks/A-01.md", "entry:", "baseline: none\nentry:")]):
            root = legacy(self.parent / str(i))
            put(root, file, (root / file).read_text().replace(old, new))
            before = snapshot(root)
            with self.assertRaises(core.Error):
                core.upgrade(root, to=4)
            self.assertNotEqual(cli("ledger.py", "sync", "--ledger", root, "--write", "--code", SCRIPTS).returncode, 0)
            self.assertEqual(snapshot(root), before)

    def test_foreign_writer_and_external_adapter(self):
        root = legacy(self.root)
        result = cli("backlog.py", "update", "--backlog", root, "--task", "B-01", "--status", "blocked")
        self.assertIn("writer.variant", result.stderr)
        put(root, "STATE.md", (root / "STATE.md").read_text().replace("directory ", "external "))
        with self.assertRaisesRegex(core.Error, "storage.adapter"):
            core.upgrade(root, dry_run=True)

    def test_review_query_clients(self):
        root = legacy(self.root, "backlog", True)
        for version in (3, 4):
            if version == 4:
                self.apply(root)
            before = snapshot(root)
            for script, flag in (("ledger.py", "--ledger"), ("backlog.py", "--backlog")):
                result = cli(script, "query", flag, root, "--csv", "evidence/tests.csv",
                             "--where", "project=client", "--columns", "file,basis")
                self.assertEqual(result.stdout, "file,basis\nt.py,read\n", result.stderr)
                result = cli(script, "query", flag, root, "--project", "client")
                self.assertIn("A-01", result.stdout)
                self.assertIn("B-01", result.stdout)
            self.assertEqual(snapshot(root), before)

    def test_interrupt_each_transition_and_each_top_level_move(self):
        sample = legacy(self.parent / "sample")
        boundaries = []
        core.upgrade(sample, to=4, review=core.upgrade(sample, dry_run=True)["source"], interrupt=boundaries.append)
        for i, boundary in enumerate(boundaries):
            with self.subTest(boundary):
                root = legacy(self.parent / str(i))
                before = snapshot(root)
                reviewed = core.upgrade(root, dry_run=True)["source"]
                with self.assertRaises(Crash):
                    core.upgrade(root, to=4, review=reviewed, interrupt=stop_at(boundary))
                if boundary != "complete":
                    with self.assertRaisesRegex(core.Error, "upgrade.pending"):
                        core.probe(root)
                core.upgrade(root, resume=True)
                self.assertTrue(core.upgrade(root, verify=True)["verified"])
                core.upgrade(root, rollback=True)
                self.assertEqual(snapshot(root), before)

    def test_interrupted_rollback_and_unrelated_edits(self):
        for i, boundary in enumerate(("withdrawing", "move:waves", "restoring", "move:tasks", "rolled-back")):
            root = legacy(self.parent / str(i))
            before = snapshot(root)
            self.apply(root)
            put(root, "later.txt", "keep")
            with self.assertRaises(Crash):
                core.upgrade(root, rollback=True, interrupt=stop_at(boundary))
            core.upgrade(root, resume=True)
            self.assertEqual((root / "later.txt").read_text(), "keep")
            self.assertEqual(snapshot(root), before | {"later.txt": snapshot(root)["later.txt"]})

    def test_reject_stale_reviews_stage_and_rollback(self):
        root = legacy(self.root)
        digest = core.upgrade(root, dry_run=True)["source"]
        put(root, "note", "added")
        with self.assertRaisesRegex(core.Error, "upgrade.review"):
            core.upgrade(root, to=4, review=digest)
        digest = core.upgrade(root, dry_run=True)["source"]
        with self.assertRaises(Crash):
            core.upgrade(root, to=4, review=digest, interrupt=stop_at("staged"))
        put(root, "note", "newer")
        with self.assertRaisesRegex(core.Error, "upgrade.stale"):
            core.upgrade(root, resume=True)
        core.upgrade(root, rollback=True)
        self.apply(root)
        put(root, "policy.json", "changed")
        with self.assertRaisesRegex(core.Error, "upgrade.stale"):
            core.upgrade(root, rollback=True)
        self.assertEqual((root / "policy.json").read_text(), "changed")

    def test_plugin_cli_and_orphan_storage(self):
        isolated = patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        isolated.start()
        self.addCleanup(isolated.stop)
        code = self.parent / "code"
        subprocess.run(["git", "init", "-q", "-b", "main", code], check=True)
        subprocess.run(["git", "-C", code, "-c", "user.name=Demo", "-c", "user.email=t@example.org",
                        "commit", "--allow-empty", "-qm", "base"], check=True)
        result = cli("ledger.py", "init", "--ledger", self.root, "--name", "demo", "--code", code)
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in (["sync", "--write"], ["doctor"], ["validate"], ["query", "--task", "PREP-01"], ["cost"]):
            result = cli("ledger.py", *command, "--ledger", self.root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        marker = (self.root / ".git").read_bytes()
        self.apply(self.root)
        self.assertEqual(read(self.root / "ledger.json")["profile"], "orphan-worktree")
        self.assertEqual((self.root / ".git").read_bytes(), marker)
        core.upgrade(self.root, rollback=True)
        self.assertEqual((self.root / ".git").read_bytes(), marker)

    @unittest.skipUnless(os.getenv("DEVBACKLOG_ARDA_8561E7A"), "optional pinned source export")
    def test_arda_pinned_export(self):
        root = shutil.copytree(os.environ["DEVBACKLOG_ARDA_8561E7A"], self.root)
        preview = core.upgrade(root, dry_run=True)
        self.assertEqual(preview["counts"], dict(phases=45, requirements=47, tasks=167, accepted=54,
                                                 archived=48, checkpoints=82, evidence=241))
        self.assertEqual(preview["revision"], 32)
        self.assertEqual(preview["latest"], "checkpoints/PLAN-27.md")
        self.assertEqual(preview["review"][0]["priority"], ["RE-22", "COMPAT-01"])
        self.assertIn("DYN-01", preview["review"][0]["preferred"])
        before = snapshot(root)
        self.apply(root)
        self.assertEqual(core.Tree(root).resolve("COMPAT-01.1"), "v3-P41/COMPAT-01/s1")
        self.assertEqual(core.upgrade(root, verify=True)["permission_expansions"], [])
        core.upgrade(root, rollback=True)
        self.assertEqual(snapshot(root), before)
