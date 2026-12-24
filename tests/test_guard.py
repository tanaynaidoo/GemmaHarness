"""Tests for payload_guard & coverage_planner."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import approval_queue as aq, brain_db as db, coverage_planner as cp
import payload_guard as pg, engine_config as cfg

class TestP4GuardV2(unittest.TestCase):
    _tpl: Path
    @classmethod
    def setUpClass(cls):
        d = Path(tempfile.mkdtemp(prefix="p4gv_"))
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
        d = Path(tempfile.mkdtemp(prefix="p4gs_")); shutil.copytree(self._tpl, d, dirs_exist_ok=True); self.addCleanup(shutil.rmtree, d, True); return d

    def test_safe_write_blocks_syntax_sha_and_protected(self):
        rp = self._sb()
        self.assertFalse(pg.safe_write_py("bin/gharness.py", "x=1\n", root=rp)["ok"])
        self.assertFalse(pg.safe_write_py("lib/p3_foo.py", "x=1\n", root=rp)["ok"])
        ok1 = pg.safe_write_py("lib/demo_g.py", "def hi(): return 1\n", root=rp)
        self.assertTrue(ok1["ok"])
        bad_syn = pg.safe_write_py("lib/demo_g.py", "def broken(:\n", root=rp)
        self.assertFalse(bad_syn["ok"])
        self.assertEqual((rp / "lib/demo_g.py").read_text("utf-8"), "def hi(): return 1\n")
        bad_sha = pg.safe_write_py("lib/demo_g.py", "def hi(): return 2\n", root=rp, expected_sha12="000000000000")
        self.assertEqual(bad_sha["error"], "sha12_mismatch")

    def test_safe_patch_anchors_and_backup(self):
        rp = self._sb()
        pg.safe_write_py("lib/demo_p.py", "A = 1\nB = 1\n", root=rp)
        self.assertEqual(pg.safe_patch_py("lib/demo_p.py", "Z = 9", "Z = 0", root=rp)["error"], "anchor_not_found")
        self.assertTrue(pg.safe_patch_py("lib/demo_p.py", "= 1", "= 2", root=rp)["error"].startswith("anchor_ambiguous"))
        r = pg.safe_patch_py("lib/demo_p.py", "A = 1", "A = 3", root=rp)
        self.assertTrue(r["ok"] and r["backup"])
        self.assertIn("A = 3", (rp / "lib/demo_p.py").read_text("utf-8"))

    def test_coverage_planner_ranks_and_queues(self):
        rp = self._sb()
        (rp / "lib/sample_hub.py").write_text("def alpha(): return 1\nclass Beta: pass\n", "utf-8")
        with db.connect(rp) as con:
            con.execute("INSERT INTO capability_gaps VALUES (?,?,?,?,?,?,?,?)",
                        ("untested:lib/sample_hub.py", "coverage", "high", "ev", "add tests", 0.92, "proposed", db.utc_now()))
            con.execute("INSERT INTO capability_gaps VALUES (?,?,?,?,?,?,?,?)",
                        ("untested:lib/core_seal.py", "coverage", "critical", "ev", "sealed", 0.99, "proposed", db.utc_now()))
        pl = cp.plan_top_gaps(limit=5, root=rp)
        self.assertEqual(pl["count"], 1)
        self.assertEqual(pl["plans"][0]["target"], "lib/sample_hub.py")
        self.assertIn("alpha", pl["plans"][0]["ast"]["functions"])
        blk = cp.queue_coverage_plan("untested:lib/core_seal.py", root=rp)
        self.assertEqual(blk["status"], "BLOCKED_PROTECTED")
        q = cp.queue_coverage_plan("untested:lib/sample_hub.py", run_id="cov_t1", root=rp)
        self.assertEqual((q["ok"], q["status"]), (True, "AWAITING_APPROVAL"))
        self.assertEqual(len(aq.list_pending(root=rp)), 1)

    def test_seal_intact(self):
        self.assertTrue(cfg.guard_v1_and_g1(self._tpl)["ok"])

def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TestP4GuardV2)).wasSuccessful()

if __name__ == "__main__":
    ok = run_all(); print("P4_GUARD_V2_TESTS", "ALL_PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
