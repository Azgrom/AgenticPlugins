"""Independent branches, Arda allocation races and a clean but lossy merge."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fixtures_v4 import bundle, core, fresh
from core.storage import snapshot


class MergeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = fresh(Path(tmp.name) / "plan")
        isolated = patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                              GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="t@example.invalid",
                              GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="t@example.invalid")
        isolated.start()
        self.addCleanup(isolated.stop)
        self.git("init", "-q", "-b", "main")
        self.base = self.commit("base")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args], capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def branches(self, left, right):
        core.add(self.root, **left)
        tip = self.commit("destination")
        self.git("switch", "-qc", "incoming", self.base)
        core.add(self.root, **right)
        return tip, self.commit("incoming")

    def test_clean_loss_disjoint_merge_and_stale_tip(self):
        tip, other = self.branches(bundle("compat"), bundle("audio"))
        with self.assertRaisesRegex(core.Error, "merge.lost"):
            core.check_merge(self.root, "main", tip, other)
        self.git("merge", "--no-commit", "--no-ff", "main")
        before = snapshot(self.root)
        self.assertTrue(core.check_merge(self.root, "main", tip, other)["valid"])
        self.assertEqual(snapshot(self.root), before)
        self.git("branch", "-f", "main", other)
        with self.assertRaisesRegex(core.Error, "merge.stale"):
            core.check_merge(self.root, "main", tip, other)

    def test_compat_audio_then_audio_dyn_alias_collisions(self):
        tip, other = self.branches(bundle("compat", aliases=["P41", "R44", "PLAN-25"]),
                                   bundle("audio", aliases=["P41", "R44", "PLAN-25"]))
        with self.assertRaisesRegex(core.Error, "merge.duplicate.*PLAN-25"):
            core.check_merge(self.root, "main", tip, other)
        self.git("switch", "-qc", "renumbered", self.base)
        core.add(self.root, **bundle("audio", aliases=["P42", "R45"]))
        tip = self.commit("audio renumbered")
        self.git("switch", "-qc", "dyn", self.base)
        core.add(self.root, **bundle("dyn", aliases=["P42", "R45"]))
        other = self.commit("dyn")
        with self.assertRaisesRegex(core.Error, "merge.duplicate.*R45"):
            core.check_merge(self.root, "renumbered", tip, other)

    def test_separate_code_and_ledger_refresh_only_owned_outputs(self):
        from fixtures_v4 import POLICY, RUN, finish, accept, put
        ledger = self.root.parent / "ledger"
        core.init(ledger, "demo", "test", POLICY, code=self.root)
        for _ in range(5):
            finish(ledger, core.next_step(ledger)["step"])
        accept(ledger, "prep/prepare")
        data = bundle()
        data["task"]["baseline"] = self.base[:12]
        core.add(ledger, **data)
        key = "audio/study/read"
        old = core.context(ledger, key)["version"]
        entry = core.claim(ledger, key, "worker", old)
        put(self.root, "src/audio/output", "ok")
        with self.assertRaisesRegex(core.Error, "write.stale"):
            core.checked_write(ledger, key, entry["token"], old, {"status": "finished"}, evidence=RUN)
        updated = core.context(ledger, key)["version"]
        core.checked_write(ledger, key, entry["token"], updated, {"status": "in_progress"})
        put(self.root, "src/elsewhere", "unowned")
        updated = core.context(ledger, key)["version"]
        with self.assertRaisesRegex(core.Error, "write.code"):
            core.checked_write(ledger, key, entry["token"], updated, {"status": "finished"}, evidence=RUN)

    def test_clean_merge_stale_checkpoint(self):
        from fixtures_v4 import finish, accept
        core.add(self.root, **bundle())
        base = self.commit("scope")
        finish(self.root, "audio/study/read")
        accept(self.root, "audio/study")
        tip = self.commit("accept")
        self.git("switch", "-qc", "more", base)
        core.add(self.root, steps=[core.step("audio/study/additional", "Verify additions")],
                 expected=core.inspect(self.root, "audio/study")["version"])
        other = self.commit("expand")
        self.git("merge", "--no-commit", "--no-ff", "main")
        with self.assertRaisesRegex(core.Error, "checkpoint.stale"):
            core.check_merge(self.root, "main", tip, other)
