"""Cycle 2.0 core tests (rev 2.0.30)."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"lib"))
import brain_db as db, cycle_engine as eng, error_diagnoser as diag, error_seeds as es
import grammar as gram, repo_graph as graph, self_model as sm, engine_config as cfg

class TestP4CoreV2(unittest.TestCase):
    _tpl: Path
    @classmethod
    def setUpClass(cls):
        d = Path(tempfile.mkdtemp(prefix="p4tpl_"))
        for s in ("bin","lib","tests","config","state/p4"): (d / s).mkdir(parents=True, exist_ok=True)
        rels = ["bin/gharness.py","lib/core_seal.py","lib/ast_repairs.py","config/core_manifest.json"]
        mp = ROOT / "config/core_manifest.json"
        if mp.is_file(): rels += list(json.loads(mp.read_text("utf-8")).get("files", {}))
        for rel in set(rels):
            src = ROOT / rel
            if src.is_file():
                dst = d / rel; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_bytes(src.read_bytes())
        es.init_error_kb(d); cls._tpl = d
    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls._tpl, ignore_errors=True)
    def _sb(self):
        d=Path(tempfile.mkdtemp(prefix="p4c_")); shutil.copytree(self._tpl,d,dirs_exist_ok=True); self.addCleanup(shutil.rmtree,d,True); return d

    def test_seeds_hash_refresh(self):
        rp = self._sb()
        # Simulate stale B27 DB row with broad regex + outdated meta hash
        with db.connect(rp) as con:
            con.execute("UPDATE error_signatures SET regex_patterns_json='[\"sqlite3\\\\.operationalerror\"]' WHERE error_class='sqlite_schema'")
            con.execute("UPDATE meta SET value='stale_hash' WHERE key='error_kb_sha12'")
        es._READY_CACHE.pop(str(cfg.brain_db_path(rp)), None)
        r = es.ensure_error_kb(rp)
        self.assertTrue(r["refreshed"])
        self.assertEqual(diag.classify_error("sqlite3.OperationalError: disk I/O error",root=rp)["error_class"],"unknown_error")
        self.assertFalse(es.ensure_error_kb(rp)["refreshed"])

    def test_diag_12(self):
        rp = self._sb()
        for t,rc,e in [
            ("G1_GUARD_AND_EDITOR_BEGIN blocked",None,"g1_blocked"),("v1_seal mismatch",None,"seal_violation"),
            ("SyntaxError: invalid syntax",None,"syntax_error"),("ModuleNotFoundError: No module named 'x'",None,"import_error"),
            ("timed out",124,"timeout_15s"),("anchor not found",None,"anchor_no_match"),
            ("multiple anchor matches",None,"anchor_multi_match"),("AssertionError: x",None,"test_assertion"),
            ("database is locked",None,"sqlite_locked"),("no such column: f",None,"sqlite_schema"),
            ("FileNotFoundError: a.py",None,"missing_file"),("PermissionError: denied",None,"permission_error"),
        ]: self.assertEqual(diag.classify_error(t,returncode=rc,root=rp)["error_class"],e)
        sv = diag.classify_error("v1_seal mismatch",root=rp)["recovery_candidates"]
        self.assertEqual([c["requires_approval"] for c in sv],[False,True])

    def test_grammar(self):
        rp = self._sb()
        (rp/"lib/demo_mod.py").write_text('"""D."""\ndef compute_gap(): return 1\n',"utf-8")
        graph.scan_and_index(rp)
        fr = gram.extract_frame("repair lib/demo_mod.py compute_gap; if test fails then inspect sqlite db without touching g1",root=rp)
        self.assertTrue(fr["multi_step"] and "compute_gap" in fr["target_symbols"] and "forbid_g1" in fr["constraints"])
        self.assertEqual(gram.extract_frame("patch bin/gharness.py",root=rp)["risk_tier"],"blocked_g1")

    def test_engine_rev_and_retry_alt(self):
        self.assertTrue(eng.ENGINE_REV.startswith("2.0."))
        rp = self._sb(); seen = []
        ex = lambda s,st,c: (seen.append(st),(False,"timed out rc=124",{}) if len(seen)==1 else (True,"",{"ok":True}))[1]
        r = eng.run_cycle("retry",steps=[{"action":"cr","target":"d"}],executor=ex,max_retries=2,root=rp)
        self.assertEqual((r["status"],r["engine_rev"],r["total_retries"],len(set(seen))),("PASS",eng.ENGINE_REV,1,2))

    def test_retry_mutating_needs_approval(self):
        rp = self._sb(); seen = []
        ex = lambda s,st,c: (seen.append(st),(False,"SyntaxError: bad",{}) if len(seen)==1 else (True,"",{}))[1]
        r1 = eng.run_cycle("mut",steps=[{"action":"c","target":"x"}],executor=ex,approval_granted=False,root=rp)
        self.assertEqual((r1["status"],len(seen)),("AWAITING_APPROVAL",1))
        seen.clear()
        r2 = eng.run_cycle("mut2",steps=[{"action":"c","target":"x"}],executor=ex,approval_granted=True,root=rp)
        self.assertEqual((r2["status"],len(seen)),("PASS",2))

    def test_impasse_and_initial_gate(self):
        rp = self._sb(); fg = lambda s,st,c: (False,"Frozen G1 blocked edit",{})
        for g in ("a","b"): self.assertEqual(eng.run_cycle(g,steps=[{"action":"x","target":"t1"}],executor=fg,root=rp)["status"],"IMPASSE")
        with db.connect(rp) as con:
            self.assertGreaterEqual(con.execute("SELECT recurrence_count FROM impasse_log WHERE error_class='g1_blocked'").fetchone()[0],2)
        self.assertEqual(eng.run_cycle("w",steps=[{"action":"p","target":"x","writes_code":True}],executor=lambda s,st,c:(True,"",{}),approval_granted=False,root=rp)["status"],"AWAITING_APPROVAL")

    def test_self_model_ro_and_seal(self):
        empty = Path(tempfile.mkdtemp(prefix="p4empty_")); self.addCleanup(shutil.rmtree,empty,True)
        self.assertEqual(sm.build_self_model(empty,guard_cache={"ok":True,"v1_ok":True,"g1_ok":True})["sqlite_integrity"],"missing_db")
        self.assertFalse((empty/"state/p4/brain.sqlite").exists())
        self.assertTrue(cfg.guard_v1_and_g1(self._tpl)["ok"])

def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TestP4CoreV2)).wasSuccessful()

if __name__ == "__main__":
    ok = run_all(); print("P4_CORE_V2_TESTS","ALL_PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
