from unittest.mock import patch

from support import Case, POLICY, STEP, TASK, REVIEW, core, put, storage
from bridge import route


class BoundaryTests(Case):
    def test_scope_call_and_evidence_identity(self):
        self.setup_plan()
        token = self.start()
        with self.assertRaisesRegex(core.Error, "check.authorization"):
            self.act("check", dict(token=token, allow={"unit": ["different"]}))
        result = self.act("check", dict(token=token, allow=self.profiles))
        run = self.cli("evidence", "--step", STEP, "--run", result["run"])["evidence"]
        self.assertEqual(run["counts"], {"passed": 1, "failed": 0, "skipped": 0})
        self.assertEqual(run["results"][0]["log_sha256"], storage.sha(b"ok\n"))
        self.assertEqual(run["inputs"], self.resume()["artifacts"]["inputs"])
        self.assertNotIn(token, str(run))
        put(self.workspace, "out", "new")
        with self.assertRaisesRegex(core.Error, "write.stale"):
            self.act("review", dict(REVIEW, token=token), version=result["version"])
        with self.assertRaisesRegex(core.Error, "evidence.stale"):
            self.act("review", dict(REVIEW, token=token))
        second = self.act("check", dict(token=token, allow=self.profiles))
        self.assertNotEqual(result["run"], second["run"])
        self.act("review", dict(REVIEW, token=token))
        put(self.workspace, "in", "still newer")
        with self.assertRaisesRegex(core.Error, "evidence.stale"):
            self.act("complete", dict(token=token))

    def test_failed_check_and_missing_artifact(self):
        self.profiles["unit"][-1] = "raise SystemExit(8)"
        self.setup_plan()
        token = self.start()
        result = self.cli("check", "--step", STEP, "--session", "a", "--expected", self.resume()["version"],
                          data=dict(token=token, allow=self.profiles), rc=1)
        self.assertEqual(result["phase"], "review")
        self.assertEqual(self.resume()["failed"][0]["exit"], 8)
        with self.assertRaisesRegex(core.Error, "evidence.stale"):
            self.act("review", dict(REVIEW, token=token))
        (self.workspace / "out").rename(self.workspace / "missing")
        with self.assertRaisesRegex(core.Error, "artifact.missing"):
            self.act("check", dict(token=token, allow=self.profiles))
        (self.workspace / "in").rename(self.workspace / "missing2")
        self.assertEqual(self.resume()["phase"], "needs_replan")

    def test_failure_survives_handoff(self):
        self.profiles["unit"][-1] = "raise SystemExit(7)"
        self.setup_plan()
        token = self.start()
        self.act("check", dict(token=token, allow=self.profiles))
        self.act("suspend", dict(token=token, next="Investigate failures"))
        b = self.call("resume", "--session", "other")
        self.assertEqual(b["state"]["failure"]["exit"], 7)
        self.assertFalse(b["eligible"])

    def test_acceptance_pending_and_verbatim_scope(self):
        self.setup_plan(policy=dict(POLICY, human=True))
        result = self.finish()
        self.assertEqual(self.call("resume")["boundary"], "awaiting_acceptance")
        before = storage.snapshot(self.root)
        with self.assertRaisesRegex(core.Error, "awaiting_acceptance"):
            self.accept(result)
        decision = dict(decision="approve", scope=TASK, snapshot=result["task_version"], words="I approve this inventory",
                        date="2025-01-01", source="user message 4")
        for override in (dict(words=""), dict(words="No"), dict(words="I do not approve"), dict(words="Yes?"),
                         dict(words="Looks nice"), dict(words="I might approve"), dict(words="Approve only after review"),
                         dict(scope="other"), dict(snapshot="old"), dict(decision="reject")):
            with self.assertRaises(core.Error):
                self.accept(result, approval=decision | override)
        self.assertEqual(before, storage.snapshot(self.root))
        self.accept(result, approval=decision)
        cp = core.Tree(self.root).checkpoint(TASK)
        self.assertEqual(cp["acceptance"], 'human "I approve this inventory" (user message 4, 2025-01-01)')
        before = storage.snapshot(self.root)
        for _ in range(2):
            self.assertEqual(self.resume()["boundary"], "accepted")
            self.assertIsNone(self.call("next")["step"])
            self.call("recover", "--step", STEP)
        self.assertEqual(before, storage.snapshot(self.root))

    def test_additional_human_stop_wins(self):
        self.setup_plan()
        result = self.finish(stop="Human delivery review")
        self.assertEqual(result["boundary"], "awaiting_acceptance")
        self.assertEqual(self.call("next")["stops"][STEP], "Human delivery review")
        with self.assertRaisesRegex(core.Error, "awaiting_acceptance"):
            self.accept(result)

    def test_stale_child_and_concurrent_addition(self):
        self.setup_plan()
        result = self.finish()
        put(self.workspace, "out", "changed")
        with self.assertRaisesRegex(core.Error, "step.stale"):
            self.accept(result)
        core.add(self.root, steps=[core.step(TASK + "/another", "Verify")], expected=result["task_version"])
        with self.assertRaisesRegex(core.Error, "write.stale"):
            self.accept(result)
        with self.assertRaisesRegex(core.Error, "step.unfinished"):
            self.accept(self.resume())

    def test_non_git_receipt_and_consolidation(self):
        self.setup_plan(obligations=["unknown source"])
        step_result = self.finish()
        proof = self.accept(step_result)
        self.assertEqual(core.Tree(self.root).checkpoint(TASK)["acceptance"], "policy boundary")
        put(self.root, "knowledge/TRACKER.md", "# Missing\nFind original source")
        put(self.root, "knowledge/ADR.md", "# Choice\nUse inventory")
        preview = self.call("close", "--task", TASK)
        self.assertEqual(preview["candidates"]["knowledge/ADR.md"], "ADR")
        form = dict(preview["form"], need="Inputs", change="Inventory", approach="Read", reviewer="Morgan",
                    owners=[dict(kind="TRACKER", link="knowledge/TRACKER.md#Missing",
                                 source="inventory", uncertainty="unknown")])
        with self.assertRaisesRegex(core.Error, "obligation.unassigned"):
            self.call("close", "apply", "--task", TASK, data=form)
        form["obligations"]["unknown source"] = "knowledge/TRACKER.md#Missing"
        put(self.workspace, "out", "modified")
        with self.assertRaisesRegex(core.Error, "step.stale"):
            self.call("close", "apply", "--task", TASK, data=form)
        put(self.workspace, "out", "output")
        self.assertEqual(self.call("close", "validate", "--task", TASK, data=form)["proof"], proof["proof"])
        result = self.call("close", "apply", "--task", TASK, data=form)
        self.assertNotIn("project_closed", preview)
        self.assertFalse(result["project_closed"])
        before = storage.snapshot(self.root)
        self.assertEqual(self.call("close", "apply", "--task", TASK, data=form), result)
        self.assertEqual(before, storage.snapshot(self.root))
        self.assertEqual(core.receipt(self.root, TASK)["hash"], result["receipt"])
        core.invalidate(self.root, TASK, proof["proof"], "missing data")
        with self.assertRaisesRegex(core.Error, "consolidate.unaccepted"):
            self.call("close", "--task", TASK)

    def test_tampered_previous_evidence(self):
        self.setup_plan()
        result = self.finish()
        run = core.evidence(self.root, STEP, result["run"])
        path = route(STEP) + "/runs/" + run["previous"] + ".json"
        put(self.root, path, dict(storage.read(self.root / path), exit=1))
        with self.assertRaisesRegex(core.Error, "evidence.chain"):
            self.accept(result)

    def test_unconfigured_command_never_executes(self):
        self.setup_plan(policy=dict(POLICY, checks=["untrusted"]))
        t = self.start()
        with patch("subprocess.run") as run:
            with self.assertRaisesRegex(core.Error, "check.unconfigured"):
                self.act("check", dict(token=t, allow=self.profiles))
            run.assert_not_called()
