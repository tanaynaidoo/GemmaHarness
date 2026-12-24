"""Tests for approval_queue, brain_bridge & honest two-axis self_model."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"lib"))
import approval_queue as aq, brain_bridge as br, brain_db as db
import error_seeds as es, knowledge_kb as kb, self_model as sm, engine_config as cfg

class TestP4BridgeV2(unittest.TestCase):
    _tpl: Path
    @classmethod
    def setUpClass(cls):
        d = Path(tempfile.mkdtemp(prefix="p4br_"))
        for s in ("bin","lib","tests","config","state/p4"): (d/s).mkdir(parents=True, exist_ok=True)
        rels = ["bin/gharness.py","lib/core_seal.py","lib/ast_repairs.py","config/core_manifest.json"]
        mp = ROOT/"config/core_manifest.json"
        if mp.is_file(): rels += list(json.loads(mp.read_text("utf-8")).get("files", {}))
        for rel in set(rels):
            src = ROOT/rel
            if src.is_file():
                dst = d/rel; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_bytes(src.read_bytes())
        db.init_db(d); kb.init_kb(d); es.init_error_kb(d); aq.init_queue(d); cls._tpl = d
    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls._tpl, ignore_errors=True)
    def _sb(self):
        d=Path(tempfile.mkdtemp(prefix="p4bs_")); shutil.copytree(self._tpl,d,dirs_exist_ok=True); self.addCleanup(shutil.rmtree,d,True); return d

    def test_approval_queue_lifecycle(self):
        rp = self._sb()
        q1 = aq.enqueue("c2_1", 1, "patch", "lib/x.py", "demo", root=rp)
        q2 = aq.enqueue("c2_2", 1, "patch", "lib/y.py", "demo", root=rp)
        self.assertEqual(len(aq.list_pending(root=rp)), 2)
        self.assertFalse(aq.is_approved(q1["approval_id"], root=rp))
        aq.decide(q1["approval_id"], "approved", "ok", root=rp)
        aq.decide(q2["approval_id"], "rejected", "no", root=rp)
        self.assertTrue(aq.is_approved(q1["approval_id"], root=rp))
        self.assertFalse(aq.is_approved(q2["approval_id"], root=rp))
        self.assertEqual(len(aq.list_pending(root=rp)), 0)

    def test_bridge_analyze_prompt_error_and_coding(self):
        rp = self._sb()
        a1 = br.analyze_prompt("repair sqlite brain db without touching g1", root=rp)
        self.assertIsNone(a1["diagnosis"]); self.assertIn("sqlite_wal_tx", a1["recommended_patterns"])
        a2 = br.analyze_prompt("SyntaxError: invalid syntax in lib/foo.py line 3", root=rp)
        self.assertIsNotNone(a2["diagnosis"]); self.assertEqual(a2["diagnosis"]["error_class"], "syntax_error")

    def test_bridge_plan_and_queue_protects_g1_and_v1(self):
        rp = self._sb()
        r_blk = br.plan_and_queue_cycle("bad", steps=[{"action":"patch","target":"bin/gharness.py","writes_code":True}], root=rp)
        self.assertEqual((r_blk["ok"], r_blk["status"]), (False, "BLOCKED_PROTECTED"))
        r_q = br.plan_and_queue_cycle("ok", steps=[{"action":"patch","target":"lib/demo.py","writes_code":True}], root=rp)
        self.assertEqual((r_q["ok"], r_q["status"], len(r_q["queued"])), (True, "AWAITING_APPROVAL", 1))
        self.assertEqual(len(aq.list_pending(root=rp)), 1)

    def test_self_model_two_axis_honest(self):
        rp = self._sb()
        with db.connect(rp) as con:
            for i in range(5):
                con.execute("INSERT INTO capability_gaps VALUES (?,?,?,?,?,?,?,?)",
                            (f"untested:lib/h{i}.py","coverage","high","ev","test",0.9,"proposed",db.utc_now()))
        rep = sm.build_self_model(rp)
        self.assertLess(rep["repo_coverage"], rep["brain_health"])
        self.assertIn("repo_coverage=", sm.render_self_model(rep))

    def test_seal_intact(self):
        self.assertTrue(cfg.guard_v1_and_g1(self._tpl)["ok"])

def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TestP4BridgeV2)).wasSuccessful()

if __name__ == "__main__":
    ok = run_all(); print("P4_BRIDGE_TESTS", "ALL_PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
