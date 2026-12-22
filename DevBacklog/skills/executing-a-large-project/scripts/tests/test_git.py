"""Two local branches, isolated pins, dirty-code drift and two-parent integration."""
import os
import subprocess
from unittest.mock import patch

from support import Case, POLICY, STEP, TASK, bundle, core, put, storage
from fixtures_v4 import accept, finish


class GitTests(Case):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                         GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                         GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid")
        env.start()
        self.addCleanup(env.stop)

    def git(self, root, *args):
        return subprocess.run(["git", "-C", root, *args], text=True, check=True,
                              capture_output=True).stdout.strip()

    def save(self, root, msg):
        self.git(root, "add", ".")
        self.git(root, "commit", "-qm", msg)
        return self.git(root, "rev-parse", "HEAD")

    def git_plan(self):
        self.git(self.workspace, "init", "-q", "-b", "main")
        tip = self.save(self.workspace, "base")
        core.init(self.root, "demo", "Test", POLICY, code=self.workspace, profile="orphan-worktree")
        for _ in range(5):
            finish(self.root, core.next_step(self.root)["step"])
        accept(self.root, "prep/prepare")
        data = bundle()
        data["task"].update(baseline=tip[:12])
        data["steps"][0].update(owns=["out"], execution=dict(profiles=self.profiles, inputs=["in"]))
        core.add(self.root, **data)

    def test_owned_and_unowned_dirty_code(self):
        self.git_plan()
        version = self.resume()["version"]
        token = self.start()
        put(self.workspace, "out", "local edits")
        b = self.resume()
        self.assertTrue(b["eligible"])
        self.assertIn("drift", b)
        with self.assertRaisesRegex(core.Error, "write.stale"):
            self.act("record", dict(token=token, note="ok"), version=version)
        self.act("record", dict(token=token, note="checked"))
        put(self.workspace, "elsewhere", "unrelated")
        self.assertEqual(self.resume()["phase"], "needs_replan")
        with self.assertRaisesRegex(core.Error, "needs_replan"):
            self.act("record", dict(token=token, note="ok"))
        self.assertEqual(self.git(self.workspace, "diff", "--name-only", "--cached"), "")
        self.assertEqual(self.git(self.workspace, "branch", "--show-current"), "main")
        self.assertEqual(self.git(self.root, "branch", "--show-current"), "ledger/demo")
        self.assertEqual((self.workspace / "elsewhere").read_text(), "unrelated")

    def test_dirty_at_claim_and_wrong_ledger_branch(self):
        self.git_plan()
        put(self.workspace, "in", "changed")
        self.assertIn("code drift", self.resume()["blockers"])
        with self.assertRaisesRegex(core.Error, "claim.ineligible"):
            self.act("claim")
        self.save(self.root, "ledger")
        self.git(self.root, "switch", "-qc", "wrong")
        with self.assertRaisesRegex(core.Error, "storage.doctor"):
            self.resume()

    def test_missing_pin_api_keeps_git_acceptance_blocked(self):
        self.git_plan()
        finished = self.finish()
        before = storage.snapshot(self.root)
        with self.assertRaisesRegex(core.Error, "api.pin_missing"):
            self.accept(finished)
        self.assertEqual(before, storage.snapshot(self.root))
        self.assertFalse(self.git(self.workspace, "for-each-ref", "refs/ledger"))

    def test_non_git_receipt_rejects_git_workspace(self):
        self.setup_plan()
        self.git(self.workspace, "init", "-q", "-b", "main")
        with self.assertRaisesRegex(core.Error, "workspace.git"):
            self.resume()

    def test_independent_branches_merge_disjoint_step_progress(self):
        other = TASK + "/other"
        self.setup_plan(more=[core.step(other, "other", owns=["another"],
                                         execution={"workspace": str(self.workspace), "receipt": "sha256"})])
        self.git(self.root, "init", "-q", "-b", "main")
        base = self.save(self.root, "base")
        incoming = self.parent / "incoming"
        self.git(self.root, "worktree", "add", "-qb", "other", str(incoming), base)
        dest = self.root
        self.start()
        dest_paths = self.git(dest, "ls-files", "--others").splitlines()
        self.root = incoming
        self.start(other, "b")
        self.assertFalse(set(self.git(incoming, "ls-files", "--others").splitlines()) & set(dest_paths))
        self.assertEqual(self.git(incoming, "diff", "--cached", "--name-only"), "")
        left = self.save(dest, "left")
        right = self.save(incoming, "right")
        self.git(dest, "merge", "--no-commit", "--no-ff", right)
        self.assertTrue(core.check_merge(dest, "main", left, right)["valid"])
        self.assertEqual(self.call("resume", "--step", STEP, root=dest)["state"]["session"], "a")
        self.assertEqual(self.call("resume", "--step", other, root=dest)["state"]["session"], "b")
