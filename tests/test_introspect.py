"""Tests for test_coverage, grouped coverage_planner & 27-check self_model."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import approval_queue as aq, brain_db as db, coverage_planner as cp
import self_model as sm, test_coverage as tc, engine_config as cfg

class TestP4IntrospectV2(unittest.TestCase):
    _tpl: Path
    @classmethod
    def setUpClass(cls):
        d = Path(tempfile.mkdtemp(prefix="p4iv_"))
        for s in ("bin", "lib", "tests", "config", "state/p4"): (d / s).mkdir(parents=True, exist_ok=True)
        rels = ["bin/gharness.py", "lib/core_seal.py", "lib/ast_repairs.py", "config/core_manifest.json"]
        mp = ROOT / "config/core_manifest.json"
        if mp.is_file(): rels += list(json.loads(mp.read_text("utf-8")).get("files", {}))
        for rel in set(rels):
            src = ROOT / rel
            if src.is_file():
                dst = d / rel; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_bytes(src.read_bytes())
        db.init_db(d); aq.init_queue(d); cls._tpl = d
    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls._tpl, ignore_errors=True)
    def _sb(self):
        d = Path(tempfile.mkdtemp(prefix="p4is_")); shutil.copytree(self._tpl, d, dirs_exist_ok=True); self.addCleanup(shutil.rmtree, d, True); return d

    def test_import_coverage_detects_alias_and_from(self):
        rp = self._sb()
        (rp / "lib/mod_a.py").write_text("def f1(): pass\n", "utf-8")
        (rp / "lib/mod_b.py").write_text("def f2(): pass\n", "utf-8")
        (rp / "lib/mod_c.py").write_text("def f3(): pass\n", "utf-8")
        (rp / "tests/test_combo.py").write_text("import mod_a as ma\nfrom mod_b import f2\n", "utf-8")
        cov = tc.build_coverage_map(rp)
        self.assertIn("lib/mod_a.py", cov)
        self.assertIn("lib/mod_b.py", cov)
        self.assertNotIn("lib/mod_c.py", cov)

    def test_planner_dedupes_and_reports_true_ast_counts(self):
        rp = self._sb()
        body = "\n".join(f"def pub_{i}(): return {i}" for i in range(15)) + "\nclass C1: pass\n"
        (rp / "lib/big_hub.py").write_text(body, "utf-8")
        with db.connect(rp) as c:
            c.execute("INSERT INTO capability_gaps VALUES (?,?,?,?,?,?,?,?)",
                      ("untested:lib/big_hub.py", "coverage", "high", "ev1", "add tests", 0.95, "proposed", db.utc_now()))
            c.execute("INSERT INTO capability_gaps VALUES (?,?,?,?,?,?,?,?)",
                      ("large:lib/big_hub.py", "maintainability", "medium", "ev2", "split", 0.85, "proposed", db.utc_now()))
        pl = cp.plan_top_gaps(limit=5, root=rp)
        self.assertEqual(pl["count"], 1)
        p0 = pl["plans"][0]
        self.assertEqual(len(p0["gap_keys"]), 2)
        self.assertEqual(p0["ast"]["total_functions"], 15)
        self.assertEqual(p0["ast"]["total_classes"], 1)
        self.assertEqual(p0["action"], "draft_unit_tests")

    def test_reconcile_dry_run_is_readonly(self):
        rp = self._sb()
        (rp / "lib/x_cov.py").write_text("def x(): pass\n", "utf-8")
        (rp / "tests/test_other.py").write_text("import x_cov as xc\n", "utf-8")
        with db.connect(rp) as c:
            c.execute("INSERT INTO capability_gaps VALUES (?,?,?,?,?,?,?,?)",
                      ("untested:lib/x_cov.py", "coverage", "high", "ev", "t", 0.9, "proposed", db.utc_now()))
        dr = tc.reconcile_untested_gaps(rp, apply=False)
        self.assertTrue(dr["ok"] and dr["dry_run"] and dr["applied"] == 0)
        self.assertEqual(len(dr["false_positives"]), 1)
        with db.connect(rp) as c:
            st = c.execute("SELECT status FROM capability_gaps WHERE gap_key='untested:lib/x_cov.py'").fetchone()[0]
        self.assertEqual(st, "proposed")

    def test_self_model_tracks_27_and_seal(self):
        self.assertIn("payload_guard", sm.MODS)
        self.assertIn("coverage_planner", sm.MODS)
        self.assertIn("test_coverage", sm.MODS)
        self.assertGreaterEqual(len(sm.MODS), 25)
        self.assertTrue(cfg.guard_v1_and_g1(self._tpl)["ok"])

def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TestP4IntrospectV2)).wasSuccessful()

if __name__ == "__main__":
    ok = run_all(); print("P4_INTROSPECT_V2_TESTS", "ALL_PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
