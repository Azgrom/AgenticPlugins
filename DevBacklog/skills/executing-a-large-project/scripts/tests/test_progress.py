from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from support import Case, POLICY, STEP, TASK, core, put, storage
from bridge import route
import work

INTENT = dict(intent="render", inputs="source", destination="out", repeat="unsafe",
              signal="ready marker", first_check="Inspect job and file")


class ProgressTests(Case):
    def test_two_sessions_conflict_overlap_and_disjoint_writes(self):
        sibling, nested = TASK + "/other", TASK + "/nested"
        self.setup_plan(more=[
            core.step(sibling, "Independent", owns=["other"], execution={"workspace": str(self.workspace), "receipt": "sha256"}),
            core.step(nested, "Overlap", owns=["out/file"], execution={"workspace": str(self.workspace), "receipt": "sha256"})])
        version = self.resume()["version"]

        def try_claim(name):
            try:
                return self.act("claim", session=name, version=version)
            except core.Error as exc:
                self.assertEqual(exc.rule, "claim.conflict")
                self.assertRegex(exc.detail, "(held|claimed) by")

        with ThreadPoolExecutor(2) as pool:
            attempts = list(pool.map(try_claim, ["a", "b"]))
        self.assertEqual(sum(bool(x) for x in attempts), 1)
        winner = "a" if attempts[0] else "b"
        key = next(x for x in attempts if x)
        with self.assertRaisesRegex(core.Error, "overlap.*held by"):
            self.act("claim", step=nested, session="c")
        self.assertEqual(self.call("next", "--session", "c")["step"], sibling)
        before = storage.snapshot(self.root)
        self.act("start", dict(token=key["token"], entry="checked"), session=winner)
        middle = storage.snapshot(self.root)
        token = self.start(sibling, "c")
        after = storage.snapshot(self.root)
        self.assertFalse((middle.keys() - before.keys()) & (after.keys() - middle.keys()))
        self.assertTrue(all(after[k] == v for k, v in middle.items()))
        self.assertNotIn(token, str([p.read_bytes() for p in self.root.rglob("*.json")]))
        self.assertEqual(self.call("resume", "--session", "c")["step"], sibling)

    def test_expiry_abandonment_and_stale_writer(self):
        self.setup_plan()
        entry = self.act("claim", ttl=1)
        with patch("time.time", return_value=9999999999):
            with self.assertRaisesRegex(core.Error, "claim.expired"):
                self.act("start", dict(entry="ok", token=entry["token"]))
        self.call("recover", "--step", STEP, "--abandoned", entry["claim"], "--reason", "worker stopped")
        self.start(session="b")
        with self.assertRaisesRegex(core.Error, "claim.expired"):
            self.act("record", dict(note="late", token=entry["token"]))
        before = self.resume(session="b")
        core.replan(self.root, TASK, {"policy": dict(POLICY, allowed=False)}, before["task_version"], "pause")
        with self.assertRaisesRegex(core.Error, "write.stale"):
            self.act("record", dict(note="late", token=entry["token"]), version=before["version"])

    def test_record_unknown_effects_and_recover_new_session(self):
        self.setup_plan()
        token = self.start()
        with self.assertRaisesRegex(core.Error, "record.secret"):
            self.act("record", dict(token=token, note="Bearer credential"))
        self.act("record", dict(INTENT, token=token))
        with self.assertRaisesRegex(core.Error, "operation.unknown"):
            self.act("check", dict(token=token, allow=self.profiles))
        self.act("record", dict(job="42", log="logs/42", observation="running", token=token))
        self.act("suspend", dict(token=token, next="Inspect job 42"))
        b = self.call("resume", "--session", "b")
        self.assertFalse(b["eligible"])
        self.assertTrue(b["recovery_only"])
        self.assertEqual(b["state"]["operation"]["job"], "42")
        self.assertIn("observed", b["state"]["operation"])
        entry = self.act("claim", session="b")
        t = entry["token"]
        with self.assertRaisesRegex(core.Error, "operation.unknown"):
            self.act("recover", dict(token=t, observation="unknown", signal="ready marker", effect="unknown"), session="b")
        self.act("recover", dict(token=t, observation="out matches inputs", signal="ready marker",
                                 effect="verified"), session="b")
        self.assertNotIn("operation", self.resume(session="b")["state"])
        self.assertIsNone(core.Tree(self.root).checkpoint(TASK))
        with self.assertRaisesRegex(core.Error, "review.required"):
            self.act("complete", dict(token=t), session="b")

    def test_check_crash_preserves_intent_and_never_relaunches(self):
        self.setup_plan()
        token = self.start()
        with patch.object(work, "checks", side_effect=RuntimeError("interrupted")) as check:
            with self.assertRaises(RuntimeError):
                self.act("check", dict(token=token, allow=self.profiles))
            b = self.call("recover", "--session", "a")
            self.assertEqual(b["state"]["operation"]["kind"], "check")
            with self.assertRaisesRegex(core.Error, "operation.unknown"):
                self.act("check", dict(token=token, allow=self.profiles))
            check.assert_called_once()

    def test_replay_every_progress_publication_boundary(self):
        self.setup_plan()
        token = self.start()
        before = storage.snapshot(self.root)
        with patch("core.execution.publish", side_effect=RuntimeError("before journal")):
            with self.assertRaises(RuntimeError):
                self.act("record", dict(token=token, note="not yet saved"))
        self.assertEqual(storage.snapshot(self.root), before)
        for i in (0, 1, 2):
            with self.subTest(index=i):
                calls = []

                def stop(name):
                    calls.append(name)
                    if len(calls) == i + 1:
                        raise RuntimeError()

                original = core.checked_write
                with patch("core.checked_write", side_effect=lambda *a, **kw: original(*a, **kw, interrupt=stop)):
                    with self.assertRaises(RuntimeError):
                        self.act("record", dict(token=token, note=str(i)))
                with self.assertRaisesRegex(core.Error, "publication.pending"):
                    self.resume()
                put(self.workspace, "unrelated", "preserve")
                self.assertTrue(self.call("recover", "--publication")["recovered"])
                self.assertFalse(self.call("recover", "--publication")["recovered"])
                self.assertEqual(self.resume()["state"]["note"], str(i))
                self.assertEqual(len(list((self.root / route(STEP) / "runs").iterdir())), i + 2)
                self.assertEqual((self.workspace / "unrelated").read_text(), "preserve")
                self.assertIsNone(core.Tree(self.root).checkpoint(TASK))

    def test_crash_after_step_publish_before_release(self):
        self.setup_plan()
        with patch("core.release", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                self.finish()
        b = self.call("recover", "--step", STEP)
        self.assertEqual(b["state"]["status"], "finished")
        self.call("recover", "--step", STEP, "--abandoned", b["claim"]["id"], "--reason", "confirmed stopped")
        self.assertIsNone(core.Tree(self.root).checkpoint(TASK))
        self.assertEqual(self.resume()["state"]["run"], b["state"]["run"])

    def test_recovery_cannot_publish_acceptance(self):
        self.setup_plan()
        self.finish()
        def crash(point):
            raise RuntimeError()
        original = core.accept
        with patch("core.accept", side_effect=lambda *a, **kw: original(*a, **kw, interrupt=crash)):
            with self.assertRaises(RuntimeError):
                self.accept(self.resume())
        with self.assertRaisesRegex(core.Error, "publication.scope"):
            self.call("recover", "--publication")
        self.assertFalse((self.root / route(TASK) / "checkpoint.json").exists())

    def test_assignment_and_stale_ownership(self):
        self.setup_plan()
        profile = core.Tree(self.root).get(STEP)["execution"]
        core.replan(self.root, STEP, {"execution": dict(profile, assignee="a")},
                    core.context(self.root, STEP)["version"], "assign")
        self.assertIn("assigned to a", self.resume(session="b")["blockers"])
        with self.assertRaisesRegex(core.Error, "claim.ineligible"):
            self.act("claim", session="b")
        token = self.start()
        core.replan(self.root, STEP, {"owns": ["other"]}, core.context(self.root, STEP)["version"], "move")
        with self.assertRaisesRegex(core.Error, "needs_replan"):
            self.act("record", dict(token=token, note="old owner"))

    def test_root_policy_change_invalidates_preparation(self):
        self.setup_plan()
        put(self.root, "policy.json", dict(POLICY, human=True))
        with self.assertRaisesRegex(core.Error, "checkpoint.stale"):
            self.resume()
