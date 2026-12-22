from support import Case, PLANNER, POLICY, STEP, TASK, core, encode, legacy, put, storage
from bridge import ledger
import contextlib
import io


class ReadTests(Case):
    def test_v3_writer_and_foreign_diagnostics(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ledger.main(["init", "--ledger", str(self.root), "--name", "demo",
                                          "--profile", "directory"]), 0)
        before = storage.snapshot(self.root)
        boot = self.cli("resume")
        self.assertEqual(boot["step"], "PREP-01.1")
        self.assertIn("ledger-v3.md", boot["next"])
        self.assertEqual(self.cli("claim", "--session", "a", "--step", "PREP-01.1", "--expected", "1",
                                  rc=2)["error"], "legacy.protocol")
        self.assertEqual(storage.snapshot(self.root), before)
        self.assertFalse(storage.side(self.root).exists())
        self.root = legacy(self.parent / "foreign", "backlog", True)
        before = storage.snapshot(self.root)
        self.assertEqual(self.cli("resume", rc=2)["error"], "legacy.foreign")
        self.assertEqual(storage.snapshot(self.root), before)
        self.assertFalse(storage.side(self.root).exists())

    def test_explicit_upgrade_and_interrupted_upgrade(self):
        legacy(self.root, "backlog", True)
        preview = core.upgrade(self.root, dry_run=True)

        def crash(point):
            if point == "saved":
                raise RuntimeError()

        with self.assertRaises(RuntimeError):
            core.upgrade(self.root, to=4, review=preview["source"], interrupt=crash)
        before = storage.snapshot(self.parent)
        self.assertEqual(self.cli("resume", rc=2)["error"], "upgrade.pending")
        self.assertEqual(storage.snapshot(self.parent), before)
        core.upgrade(self.root, resume=True)
        before = storage.snapshot(self.root)
        b = self.cli("resume", "--step", "B-01.1")
        self.assertFalse(b["eligible"])
        self.assertIn("authorization required", b["blockers"])
        self.assertEqual(b["state"]["operations"], "job 7")
        self.assertEqual(b["state"]["pending"], "scope review")
        self.assertIn("t.py", self.cli("context", "--csv", "evidence/tests.csv", "--where", "project=client")["csv"])
        self.assertEqual(storage.snapshot(self.root), before)

    def test_mismatches_ambiguous_and_missing(self):
        self.setup_plan()
        put(self.root, "STATE.md", "")
        before = storage.snapshot(self.root)
        self.assertEqual(self.cli("resume", rc=2)["error"], "root.ambiguous")
        self.assertEqual(storage.snapshot(self.root), before)
        (self.root / "STATE.md").rename(self.root / "old")
        put(self.root, "ledger.json", dict(core.Tree(self.root).descriptor, fingerprint="f" * 64))
        before = storage.snapshot(self.root)
        self.assertEqual(self.cli("resume", rc=2)["error"], "root.version")
        self.assertEqual(storage.snapshot(self.root), before)
        with self.assertRaisesRegex(core.Error, "root.missing"):
            self.call("resume", root=self.parent / "absent")

    def test_duplicate_root_rejected_before_probe(self):
        import execute
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            execute.parser().parse_args(["resume", "--ledger", "first", "--ledger", "last"])

    def test_symlink_and_invalid_artifact_path(self):
        self.setup_plan()
        (self.workspace / "out").rename(self.workspace / "target")
        (self.workspace / "out").symlink_to("target")
        with self.assertRaisesRegex(core.Error, "path.symlink"):
            self.resume()

    def test_reads_delta_and_context_loss(self):
        self.setup_plan()
        before = storage.snapshot(self.parent)
        b = self.cli("resume", "--session", "a")
        self.assertLess(len(encode(b)), 3072)
        self.assertEqual(b["step"], STEP)
        delta = self.cli("resume", "--session", "a", "--since", b["context_id"])
        self.assertTrue(delta["unchanged"])
        self.assertLess(len(encode(delta)), 512)
        self.assertLess(len(encode(self.cli("next"))), 512)
        for session, since in [("b", b["context_id"]), ("a", "bad")]:
            self.assertIn("policy", self.call("resume", "--session", session, "--since", since))
        self.assertEqual(storage.snapshot(self.parent), before)
        put(self.workspace, "out", "new")
        self.assertIn("policy", self.call("resume", "--session", "a", "--since", b["context_id"]))
        core.replan(self.root, TASK, {"policy": dict(POLICY, human=True)}, b["task_version"], "stop")
        self.assertTrue(self.call("resume", "--session", "a", "--since", b["context_id"])["policy"]["human"])

    def test_priority_section_requirement_and_csv(self):
        from support import bundle
        self.setup_plan()
        put(self.root, "knowledge/ADR.md", "# Public\nRule\n# Private\nHistory")
        core.add(self.root, **bundle("a", prefers=[TASK], docs=["knowledge/ADR.md#Public"]))
        selection = self.call("next")
        self.assertEqual(selection["step"], STEP)
        b = self.resume("a/study/read")
        self.assertIn(TASK, b["prefers"])
        self.assertNotIn(TASK, b["blockers"])
        self.assertIn("Rule", str(b))
        self.assertNotIn("History", str(b))
        d = self.cli("context", "--decision", "knowledge/ADR.md", "--section", "Public")
        self.assertEqual(d["text"], "# Public\nRule")
        self.assertEqual(self.call("context", "--requirement", "audio.scope")["text"], "confirm inputs")
        put(self.root, "evidence/table.csv", "project,file,basis\none,t.py,read\ntwo,x.py,script\n")
        item = self.call("context", "--csv", "evidence/table.csv", "--where", "project=one", "--columns", "file")
        self.assertEqual(item["csv"], "file\nt.py\n")
        with self.assertRaisesRegex(core.Error, "path.unsafe"):
            self.call("context", "--csv", "../table.csv", "--where", "project=one")
        put(self.root, "knowledge/ADR.md", "é" * 2300)
        with self.assertRaisesRegex(core.Error, "context.overflow"):
            self.call("context", "--topic", "knowledge/ADR.md")

    def test_oversize_prevents_claim_and_pending_blocks(self):
        self.setup_plan()
        key = "waves/audio/tasks/study/steps/read/state.json"
        put(self.root, key, dict(status="blocked", run=None, blocker="broken", pending="approval"))
        b = self.resume()
        self.assertIn("blocker", b["blockers"])
        self.assertIn("approval", str(b))
        with self.assertRaisesRegex(core.Error, "claim.ineligible"):
            self.act("claim")
        put(self.root, "knowledge/policy.md", "é" * 3100)
        core.replan(self.root, TASK, {"docs": ["knowledge/policy.md"]}, b["task_version"], "limit")
        self.assertEqual(self.cli("resume", "--step", STEP, rc=2)["error"], "context.overflow")
        with self.assertRaisesRegex(core.Error, "context.overflow"):
            self.act("claim", version=b["version"])

    def test_preparation_sequence_one_cli_boot(self):
        policy = storage.read(PLANNER.parent / "assets/templates/v4/policy.json")
        core.init(self.root, "demo", "Verify", policy)
        b = self.cli("resume", "--session", "a")
        self.assertEqual(b["step"], "prep/prepare/baseline")
        self.assertTrue(b["policy"]["human"])
        step = ["--session", "a", "--step", b["step"], "--expected", b["version"]]
        claim = self.cli("claim", *step)
        start = self.cli("start", *step, data={"token": claim["token"], "entry": "checked"})
        self.assertEqual(start["phase"], "working")
        probe = self.cli("resume", "--session", "a", "--since", b["context_id"])
        self.assertIn("claim", probe)
        self.assertNotIn(claim["token"], str(probe))
        self.assertIn("prep/prepare/baseline", self.resume("prep/prepare/study")["blockers"])
