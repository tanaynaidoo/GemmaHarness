import json, pathlib, sys, tempfile, unittest
LIB = pathlib.Path(__file__).resolve().parent.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import cycle_state as CS
import cycle_runtime as CV2
import reports as RP
import skill_registry as REG
import skill_store as SS
import tx_apply as TX

class TestP4AutonomousV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil as _shutil
        cls._shutil = _shutil
        cls._tmpl_td = tempfile.TemporaryDirectory()
        cls._tmpl = pathlib.Path(cls._tmpl_td.name)
        for d in ("lib", "tests", "config", "state/p4/skills"):
            (cls._tmpl / d).mkdir(parents=True, exist_ok=True)
        (cls._tmpl / "config" / "core_manifest.json").write_text(json.dumps({"files": {"lib/sealed.py": "abc"}}), "utf-8")
        (cls._tmpl / "lib" / "sample.py").write_text("def add(a, b):\n    return a + b\n", "utf-8")
        (cls._tmpl / "tests" / "test_sample_ok.py").write_text("import sys, unittest\nsys.path.insert(0,'lib')\nimport sample\nclass T(unittest.TestCase):\n    def test_a(self): self.assertEqual(sample.add(2,3),5)\n", "utf-8")
        SS.ensure_bank("orchestration_dags", domain="orchestration", tags="dag", root=cls._tmpl)
        SS.upsert_entries("orchestration_dags", [
            {"id": "dag_refactor", "title": "Refactor DAG", "category": "cycle_dag", "tags": "dag,refactor", "body": "Stages: baseline -> refactor -> verify. Query: safety_policies.", "verify_hint": "ok"},
            {"id": "dag_audit", "title": "Audit DAG", "category": "cycle_dag", "tags": "dag,audit", "body": "Stages: inspect -> report.", "verify_hint": "ok"},
            {"id": "dag_perf", "title": "Perf DAG", "category": "cycle_dag", "tags": "dag,perf", "body": "Stages: measure -> tune.", "verify_hint": "ok"},
            {"id": "dag_db", "title": "DB DAG", "category": "cycle_dag", "tags": "dag,sqlite", "body": "Stages: check -> backup.", "verify_hint": "ok"},
        ], root=cls._tmpl)
        REG.register_db("orchestration_dags", "state/p4/skills/orchestration_dags.sqlite", "orchestration", "d", ["fts5"], ["dag"], fts=("entries_fts","entries","id","title","body"), root=cls._tmpl)
        SS.ensure_bank("safety_policies", domain="safety", tags="safety,policy", root=cls._tmpl)
        SS.upsert_entries("safety_policies", [
            {"id": "pol_bak", "title": "Backup", "category": "policy", "tags": "safety,policy", "body": "Keep backup before edit.", "verify_hint": "bak"},
            {"id": "pol_ro", "title": "Readonly", "category": "policy", "tags": "safety,policy", "body": "Default readonly scans.", "verify_hint": "ro"},
            {"id": "pol_ram", "title": "RAM", "category": "policy", "tags": "safety,policy", "body": "Enforce RAM floor.", "verify_hint": "ram"},
            {"id": "pol_imp", "title": "Impasse", "category": "policy", "tags": "safety,policy", "body": "Emit honest impasse report.", "verify_hint": "imp"},
        ], root=cls._tmpl)
        REG.register_db("safety_policies", "state/p4/skills/safety_policies.sqlite", "safety", "p", ["fts5"], ["safety","policy"], fts=("entries_fts","entries","id","title","body"), root=cls._tmpl)

    @classmethod
    def tearDownClass(cls):
        cls._tmpl_td.cleanup()

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._td.name)
        self._shutil.copytree(self._tmpl, self.root, dirs_exist_ok=True)

    def tearDown(self):
        self._td.cleanup()

    def test_instructed_dry_run_and_apply_rollback(self):
        r0 = CV2.run_cycle(mode="instructed", goal="refactor sample", target_rel="lib/sample.py", apply=False, mem_avail_kb=500000, root=self.root)
        self.assertTrue(r0["ok"])
        self.assertEqual(r0["status"], "planned_dry_run")
        orig = (self.root / "lib" / "sample.py").read_text("utf-8")
        r_bad = TX.apply_patch_tx("lib/sample.py", "return a + b", "return a - b", test_suite="test_sample_ok", tag="rb", root=self.root)
        self.assertFalse(r_bad["ok"])
        self.assertEqual(r_bad["status"], "suite_failed_rolled_back")
        self.assertTrue(r_bad["rolled_back"])
        self.assertEqual((self.root / "lib" / "sample.py").read_text("utf-8"), orig)
        r_ok = TX.apply_patch_tx("lib/sample.py", "return a + b", "return (a + b)", test_suite="test_sample_ok", tag="ok", root=self.root)
        self.assertTrue(r_ok["ok"])

    def test_retry_budget_and_ram_floor(self):
        CS.record_failure("lib/sample.py", "err_x", "r1", root=self.root)
        CS.record_failure("lib/sample.py", "err_x", "r2", root=self.root)
        rb = CV2.run_cycle(mode="instructed", goal="refactor sample", target_rel="lib/sample.py", max_retries=2, mem_avail_kb=500000, root=self.root)
        self.assertTrue(rb["impasse"])
        self.assertEqual(rb["reason"], "retry_budget_exhausted")
        rl = CV2.run_cycle(mode="instructed", goal="refactor sample", target_rel="lib/other.py", mem_avail_kb=100000, root=self.root)
        self.assertTrue(rl["impasse"])
        self.assertEqual(rl["reason"], "low_ram")
        self.assertEqual(len(RP.list_reports(kind="impasse", root=self.root)), 2)

    def test_frozen_guard_and_tx_traversal(self):
        rf = TX.apply_patch_tx("lib/sealed.py", "x", "y", root=self.root)
        self.assertFalse(rf["ok"])
        self.assertEqual(rf["status"], "frozen_target_blocked")
        rt = TX.apply_patch_tx("../outside.py", "x", "y", root=self.root)
        self.assertFalse(rt["ok"])
        self.assertEqual(rt["status"], "invalid_or_missing_target")

if __name__ == "__main__":
    unittest.main()
