"""API and CLI contracts for the planning and execution maintainers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from fixtures_v4 import POLICY, RUN, SCRIPTS, accept, bundle, core, finish, fresh, put
from core.model import route, routing
from core.storage import digest, read, snapshot


class PlanningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = fresh(Path(cls.tmp.name) / "base")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        import shutil
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = shutil.copytree(self.base, Path(tmp.name) / "plan")

    def test_fresh_cli_and_templates(self):
        root = self.root.parent / "fresh"

        def run(command, *args):
            result = subprocess.run([sys.executable, "-B", SCRIPTS / "plan.py", command, "--ledger", root,
                                     *args], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        directory = SCRIPTS.parent / "assets/templates/v4"
        run("init", "--name", "demo", "--objective", "verify", "--data", directory / "policy.json")
        run("wave", "--data", directory / "wave.json")
        self.assertEqual(run("next")["step"], "prep/prepare/baseline")
        self.assertTrue(run("validate")["valid"])
        self.assertLessEqual(run("cost", "--id", "prep/prepare/baseline")["bytes"][0], 3072)
        self.assertFalse((root / "STATE.md").exists())

    def test_three_independent_additions_no_shared_paths(self):
        writes = []
        for name in ("compat", "audio", "dyn"):
            before = snapshot(self.root)
            core.add(self.root, **bundle(name))
            after = snapshot(self.root)
            writes.append({p for p in after if before.get(p) != after[p]})
        self.assertEqual(sum(map(len, writes)), len(set.union(*writes)))
        before = snapshot(self.root)
        core.validate(self.root)
        core.context(self.root, "audio/study/read")
        self.assertEqual(before, snapshot(self.root))

    def test_stubs_expansion_dependencies_impact(self):
        root = self.root
        core.add(root, **bundle("compat"))
        other = bundle("dyn", requires=["compat/study"])
        other["task"]["baseline"] = "stub"
        core.add(root, **other)
        core.add(root, **bundle("audio", prefers=["compat/study"]))
        self.assertEqual(core.queue(core.Tree(root)), ["compat/study/read", "audio/study/read"])
        self.assertEqual(core.impact(root, "compat/study"), ["compat/study", "dyn/study"])
        key = "dyn/study"
        old = core.inspect(root, key)["version"]
        core.replan(root, key, {"baseline": "none"}, old, "non-code review", expand=True)
        with self.assertRaisesRegex(core.Error, "write.stale"):
            core.replan(root, key, {"requires": []}, old, "stale")
        with self.assertRaisesRegex(core.Error, "cycle"):
            core.replan(root, "compat/study", {"requires": [key]}, core.inspect(root, "compat/study")["version"], "cycle")
        finish(root, "compat/study/read")
        self.assertNotIn("dyn/study/read", core.queue(core.Tree(root)))
        accept(root, "compat/study")
        self.assertIn("dyn/study/read", core.queue(core.Tree(root)))

    def test_recursive_routes_aliases_links_coverage(self):
        root = self.root
        data = bundle("audio", aliases=["P41"])
        core.add(root, **data)
        for value, rule in [(bundle("compat", aliases=["P41"]), "alias.duplicate"),
                            (bundle("dyn", docs=["research/missing.md"]), "link.missing")]:
            with self.assertRaisesRegex(core.Error, rule):
                core.add(root, **value)
        data = bundle("dyn")
        data["task"]["covers"] = []
        with self.assertRaisesRegex(core.Error, "coverage.mismatch"):
            core.add(root, **data)
        put(root, "research/doc.md", "## Example\ncontent")
        mapping = {f"topic-{x}": "research/doc.md" for x in range(2000)}
        pages = routing("docs", mapping)
        self.assertTrue(all(len(p) <= 3072 for p in pages.values()))
        self.assertTrue(any(len(Path(n).stem) > 1 and "index" not in n for n in pages))
        core.index_domain(root, "docs", mapping, digest({}))
        self.assertEqual(core.topic(root, "@docs/topic-101#Example")["text"], "## Example\ncontent")
        put(root, "routes/docs/index.json", {"links": {}})
        with self.assertRaisesRegex(core.Error, "route.reachability"):
            core.validate(root)

    def test_policy_sections_deltas_and_budget(self):
        root = self.root
        put(root, "research/doc.md", "# Scope\nOnly read\n# History\nirrelevant")
        core.add(root, **bundle(docs=["research/doc.md#Scope"], policy=dict(POLICY, human=True)))
        key = "audio/study/read"
        view = core.context(root, key, session="one")
        self.assertNotIn("irrelevant", str(view))
        self.assertEqual(view["policy"]["checks"], ["unit"])
        self.assertIn("confirm inputs", str(view["requirements"]))
        args = dict(since=view["context_id"], session="one")
        self.assertTrue(core.context(root, key, **args)["unchanged"])
        self.assertNotIn("unchanged", core.context(root, key, since=args["since"], session="two"))
        put(root, "research/doc.md", "# Scope\nnew constraint")
        self.assertNotIn("unchanged", core.context(root, key, **args))
        put(root, "research/doc.md", "# Scope\n" + "é" * 3200)
        with self.assertRaisesRegex(core.Error, "context.overflow"):
            core.context(root, key)
        put(root, "policy.json", dict(POLICY, unexpected_stop="approval required"))
        with self.assertRaisesRegex(core.Error, "policy.fields"):
            core.context(root, key)

    def test_local_claims_recovery_and_stale_writes(self):
        root = self.root
        data = bundle()
        a = "audio/study/read"
        b, c = "audio/study/write", "audio/study/other"
        data["steps"].extend([core.step(b, "child", owns=["src/audio/test"]),
                              core.step(c, "disjoint", owns=["src/other"])])
        core.add(root, **data)

        def attempt(key):
            try:
                return core.claim(root, key, key, core.context(root, key)["version"])
            except core.Error as error:
                self.assertEqual(error.rule, "claim.conflict")

        with ThreadPoolExecutor(3) as pool:
            entries = list(pool.map(attempt, [a, b, c]))
        self.assertEqual(sum(bool(e) for e in entries), 2)
        self.assertTrue(entries[2])
        old = entries[0] or entries[1]
        self.assertIsNone(attempt(old["step"]))
        core.release(root, old["step"], abandoned=old["claim"], reason="holder gone")
        new = attempt(old["step"])
        with self.assertRaisesRegex(core.Error, "claim.expired"):
            core.checked_write(root, old["step"], old["token"], old["version"], {"status": "ready"})
        changes = []
        for item in [new, entries[2]]:
            before = snapshot(root)
            core.checked_write(root, item["step"], item["token"], item["version"], {"status": "in_progress"})
            changes.append(snapshot(root).keys() - before.keys())
            with self.assertRaisesRegex(core.Error, "write.stale"):
                core.checked_write(root, item["step"], item["token"], item["version"], {"status": "blocked"})
        self.assertFalse(changes[0] & changes[1])

    def test_interrupt_journal_evidence_and_state(self):
        for i in range(3):
            key = f"run{i}/study/read"
            core.add(self.root, **bundle(f"run{i}"))
            expected = core.context(self.root, key)["version"]
            token = core.claim(self.root, key, "owner", expected)["token"]
            points = []

            def stop(name):
                points.append(name)
                if len(points) == i + 1:
                    raise RuntimeError("crash")

            with self.assertRaises(RuntimeError):
                core.checked_write(self.root, key, token, expected, {"status": "finished"},
                                   evidence=RUN, interrupt=stop)
            with self.assertRaisesRegex(core.Error, "publication.pending"):
                core.probe(self.root)
            self.assertTrue(core.recover(self.root)["recovered"])
            self.assertFalse(core.recover(self.root)["recovered"])
            self.assertEqual(len(list((self.root / route(key) / "runs").iterdir())), 1)
            self.assertEqual(core.Tree(self.root).state(key)["status"], "finished")

    def test_stale_acceptance_human_stop_and_evidence(self):
        root = self.root
        core.add(root, **bundle(policy=dict(POLICY, human=True)))
        key = "audio/study"
        version = core.inspect(root, key)["version"]
        run = finish(root, key + "/read")
        with self.assertRaisesRegex(core.Error, "write.stale"):
            core.accept(root, key, version, "policy boundary", "ok")
        with self.assertRaisesRegex(core.Error, "checkpoint.acceptance"):
            accept(root, key)
        accept(root, key, 'human "Accept audio" (review, 2026-12-22)')
        put(root, route(key + "/read") + "/runs/" + run["run"] + ".json", dict(RUN, step=key + "/read"))
        with self.assertRaisesRegex(core.Error, "evidence"):
            core.validate(root)

    def test_receipts_no_history_load_and_invalidation(self):
        root = self.root
        key = "audio/study"
        core.add(root, **bundle(aliases=["A-01"], obligations=["missing"]))
        core.add(root, **bundle("dyn", requires=[key]))
        with self.assertRaisesRegex(core.Error, "unaccepted"):
            core.consolidate(root, "inspect", key)
        finish(root, key + "/read")
        proof = accept(root, key)
        proposal = core.consolidate(root, "prepare", key)
        put(root, "knowledge/TRACKER.md", "# Missing\nUnverified")
        link = "knowledge/TRACKER.md#Missing"
        proposal.update(need="inputs", approach="read", change="inventory", reviewer="team",
                        owners=[dict(kind="TRACKER", link=link, source="evidence", uncertainty="open")])
        with self.assertRaisesRegex(core.Error, "obligation.unassigned"):
            core.consolidate(root, "apply", key, proposal)
        proposal["obligations"]["missing"] = link
        expected = core.consolidate(root, "validate", key, proposal)
        for _ in range(2):
            self.assertEqual(core.consolidate(root, "apply", "A-01", proposal), expected)
        tree = core.Tree(root)
        self.assertTrue(core.eligibility(tree, "dyn/study/read")["eligible"])
        self.assertFalse(any(p.startswith(route(key) + "/steps/") or p.startswith("history/") for p in tree.cache))
        self.assertIn(key, core.validate(root)["archive"])
        core.invalidate(root, key, proof["proof"], "output invalidated")
        self.assertFalse(core.context(root, "dyn/study/read")["eligible"])
        self.assertEqual(core.status(core.Tree(root), key), "needs_replan")

    def test_execution_client_examples(self):
        root = self.root
        sample = read(SCRIPTS.parent / "assets/templates/v4/client.json")
        self.assertEqual(sample["api"], core.API)
        self.assertLessEqual(sample["discovery"].items(), core.probe(root).items())
        core.add(root, **bundle())
        key = sample["context"]["step"]
        item = core.eligibility(core.Tree(root), key)
        for field, value in sample["eligibility"].items():
            self.assertEqual(item[field], value)
        expected = core.context(root, **sample["context"])["version"]
        claim = core.claim(root, key, expected=expected, **sample["claim"])
        core.release(root, key, abandoned=claim["claim"], **sample["abandon"])
        token = core.claim(root, key, expected=expected, **sample["claim"])["token"]
        result = core.checked_write(root, key, token, expected, **sample["checked_write"])
        self.assertEqual(core.evidence(root, key, result["run"])["exit"], 0)
        core.release(root, key, token=token)
        task = key.rsplit("/", 1)[0]
        proof = core.accept(root, task, core.task_version(core.Tree(root), task), **sample["accept"])
        put(root, "knowledge/audio.md", "# Inputs\nOne source")
        core.consolidate(root, "apply", task, dict(sample["receipt"], proof=proof["proof"]))
        self.assertEqual(core.receipt(root, task)["proof"], proof["proof"])
        self.assertEqual(core.recover(root), sample["recover"])

    def test_size_limits_and_duplicate_keys(self):
        root = self.root
        for name, item, limit in (("wave", "wave", 4096), ("task", "task", 4096),
                                  ("step", "steps", 2048)):
            data = bundle()
            (data[item][0] if item == "steps" else data[item])["title"] = "é" * (limit // 2)
            with self.assertRaisesRegex(core.Error, "size." + name):
                core.add(root, **data)
        put(root, "index.json", '{"waves":1,"waves":2}')
        with self.assertRaisesRegex(core.Error, "json.duplicate"):
            core.validate(root)

    def test_add_task_step_and_stale_parent(self):
        root = self.root
        core.add(root, **bundle())
        ver = core.inspect(root, "audio")["version"]
        key = "audio/detail"
        core.add(root, task=core.task(key, "Detail"), steps=[core.step(key + "/one", "First")], expected=ver)
        with self.assertRaisesRegex(core.Error, "write.stale"):
            core.add(root, task=core.task("audio/later", "Later"), steps=[core.step("audio/later/a", "A")],
                     expected=ver)
        core.add(root, steps=[core.step(key + "/two", "Next", after=[key + "/one"])],
                 expected=core.inspect(root, key)["version"])
        self.assertEqual(len(core.Tree(root).children(key)), 2)

    def test_research_retirement_and_missing_proof(self):
        root = self.root
        key = "audio/study"
        put(root, "research/old.md", "superseded")
        put(root, "knowledge/audio.md", "# Inputs\nOne source")
        core.add(root, **bundle(research=["research/old.md"]))
        finish(root, key + "/read")
        proof = accept(root, key)
        review = read(SCRIPTS.parent / "assets/templates/v4/client.json")["receipt"]
        proposal = dict(review, proof=proof["proof"], retire=["research/old.md"])
        put(root, "knowledge/link.md", "requires research/old.md")
        with self.assertRaisesRegex(core.Error, "knowledge.inbound"):
            core.consolidate(root, "apply", key, proposal)
        put(root, "knowledge/link.md", "See audio")
        core.consolidate(root, "apply", key, proposal)
        with self.assertRaisesRegex(core.Error, "topic.retired"):
            core.topic(root, "research/old.md")
        self.assertEqual((root / "research/old.md").read_text(), "superseded")
        (root / route(key) / "checkpoint.json").rename(root / "saved.json")
        with self.assertRaisesRegex(core.Error, "receipt.invalid"):
            core.receipt(root, key)

    def test_child_receipt_is_required(self):
        root = self.root
        sample = read(SCRIPTS.parent / "assets/templates/v4/client.json")
        child = fresh(root.parent / "child")
        put(child, "knowledge/audio.md", "# Inputs\nOne source")
        proposal = core.consolidate(child, "prepare", "prep/prepare") | sample["receipt"]
        receipt = core.consolidate(child, "apply", "prep/prepare", proposal)
        data = bundle(children=[dict(path="../child", owner="review", input="scope", output="result",
                                     task="prep/prepare", proof=receipt["hash"])])
        core.add(root, **data)
        self.assertTrue(core.context(root, "audio/study/read")["eligible"])
        core.invalidate(child, "prep/prepare", receipt["proof"], "changed")
        with self.assertRaisesRegex(core.Error, "child.pending"):
            core.context(root, "audio/study/read")

    def test_expired_claim_and_changed_review(self):
        from unittest.mock import patch
        root = self.root
        core.add(root, **bundle())
        key = "audio/study/read"
        version = core.context(root, key)["version"]
        with patch("core.execution.time.time", return_value=1):
            entry = core.claim(root, key, "old", version, ttl=1)
        with self.assertRaisesRegex(core.Error, "claim.expired"):
            core.checked_write(root, key, entry["token"], version, {"status": "in_progress"})
        core.release(root, key, abandoned=entry["claim"], reason="confirmed")
        finish(root, key)
        core.replan(root, key, {"title": "different outcome"}, core.inspect(root, key)["version"], "scope")
        with self.assertRaisesRegex(core.Error, "evidence.stale"):
            accept(root, "audio/study")
        self.assertTrue(core.context(root, key)["recheck"])
        finish(root, key)
        accept(root, "audio/study")
        self.assertEqual(len(list((root / route(key) / "runs").iterdir())), 2)
