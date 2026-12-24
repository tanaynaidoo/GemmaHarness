"""Tests for SHA-12 seed versioning, DAG cycle engine, approved execution & bridge intent."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"lib"))
import approval_queue as aq, brain_bridge as br, brain_db as db
import cycle_engine as eng, error_seeds as es, knowledge_kb as kb, engine_config as cfg

class TestP4EngineV2(unittest.TestCase):
    _tpl: Path
    @classmethod
    def setUpClass(cls):
        d = Path(tempfile.mkdtemp(prefix="p4e2_"))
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
        d = Path(tempfile.mkdtemp(prefix="p4es_")); shutil.copytree(self._tpl, d, dirs_exist_ok=True); self.addCleanup(shutil.rmtree, d, True); return d

    def test_seed_sha12_cache_hit_and_preserve_stats(self):
        rp = self._sb()
        self.assertFalse(db.init_db(rp)["refreshed"])
        self.assertFalse(kb.init_kb(rp)["refreshed"])
        with db.connect(rp) as con:
            pb = con.execute("SELECT playbook_id FROM playbooks LIMIT 1").fetchone()[0]
            con.execute("UPDATE playbooks SET prior_conf=0.91, runs_ok=7 WHERE playbook_id=?", (pb,))
            con.execute("DELETE FROM meta WHERE key='brain_seeds_sha12'")
            con.execute("DELETE FROM meta WHERE key='kb_sha12'")
        self.assertTrue(db.init_db(rp)["refreshed"])
        self.assertTrue(kb.init_kb(rp)["refreshed"])
        with db.connect(rp) as con:
            r = con.execute("SELECT prior_conf, runs_ok FROM playbooks WHERE playbook_id=?", (pb,)).fetchone()
            self.assertEqual((float(r["prior_conf"]), int(r["runs_ok"])), (0.91, 7))

    def test_dag_ordering_and_cycle_rejection(self):
        rp = self._sb(); seen = []
        steps = [
            {"seq": 1, "action": "s1", "target": "a", "writes_code": False, "depends_on": [2]},
            {"seq": 2, "action": "s2", "target": "b", "writes_code": False, "depends_on": []},
        ]
        res = eng.run_cycle("dag", steps=steps, executor=lambda st, sg, ctx: (seen.append(st["seq"]) or True, "ok", {}), root=rp)
        self.assertEqual(res["status"], "PASS"); self.assertEqual(seen, [2, 1])
        cyc = [
            {"seq": 1, "action": "a", "target": "x", "writes_code": False, "depends_on": [2]},
            {"seq": 2, "action": "b", "target": "y", "writes_code": False, "depends_on": [1]},
        ]
        rc = eng.run_cycle("cyc", steps=cyc, executor=lambda st, sg, ctx: (True, "ok", {}), root=rp)
        self.assertEqual(rc["status"], "BLOCKED_DAG_CYCLE")

    def test_dag_skip_downstream_on_fail(self):
        rp = self._sb()
        steps = [
            {"seq": 1, "action": "bad", "target": "a", "writes_code": False, "stop_on_fail": False},
            {"seq": 2, "action": "dep", "target": "b", "writes_code": False, "depends_on": [1]},
            {"seq": 3, "action": "ind", "target": "c", "writes_code": False, "depends_on": []},
        ]
        ex = lambda st, sg, ctx: (False, "unknown fail", {}) if st["seq"] == 1 else (True, "ok", {})
        res = eng.run_cycle("part", steps=steps, max_retries=0, executor=ex, root=rp)
        sts = {r["seq"]: r["status"] for r in res["steps"]}
        self.assertEqual(sts[1], "IMPASSE"); self.assertEqual(sts[2], "SKIPPED_DEP_FAILED"); self.assertEqual(sts[3], "PASS")

    def test_execute_approved_run_lifecycle(self):
        rp = self._sb()
        q = br.plan_and_queue_cycle("edit", steps=[{"action": "patch", "target": "lib/demo.py", "writes_code": True}], root=rp)
        b1 = eng.execute_approved_run(q["run_id"], executor=lambda st, sg, ctx: (True, "ok", {}), root=rp)
        self.assertEqual((b1["ok"], b1["status"]), (False, "AWAITING_APPROVAL"))
        aq.decide(q["queued"][0]["approval_id"], "approved", "go", root=rp)
        b2 = eng.execute_approved_run(q["run_id"], executor=lambda st, sg, ctx: (True, "ok", {}), root=rp)
        self.assertEqual((b2["ok"], b2["status"], len(b2["consumed"])), (True, "PASS", 1))
        self.assertEqual(aq.get_item(q["queued"][0]["approval_id"], root=rp)["status"], "consumed")

    def test_bridge_intent_and_engine_rev(self):
        rp = self._sb()
        self.assertEqual(eng.ENGINE_REV, "2.0.32")
        a = br.analyze_prompt("TimeoutExpired: rc=124 in tests/run.py without touching g1", root=rp)
        self.assertEqual(a["intent"], "diagnose_error")
        self.assertIn("grammar_intent", a)
        self.assertTrue(cfg.guard_v1_and_g1(self._tpl)["ok"])

def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TestP4EngineV2)).wasSuccessful()

if __name__ == "__main__":
    ok = run_all(); print("P4_ENGINE_V2_TESTS", "ALL_PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
