"""Phase 3 full-loop green-light verification suite."""
from __future__ import annotations
import hashlib, json, sqlite3, tempfile
from pathlib import Path
import ast_repairs as _rep, cycle_planner as _cpl, cycle_spec as _cs
import health_audit as _ha, multi_cycle_driver as _mcd
import repl_cycle_ext as _rce, repo_scanners as _ps, cycle_session_store as _ss

def _mk(base: Path) -> Path:
    rp = base / "Gemini" / "harness"
    for d in ("bin", "lib", "tests", "db", "state/reports", "backups/legacy_libs"):
        (rp / d).mkdir(parents=True, exist_ok=True)
    (rp / "bin/gharness.py").write_text("# G1_GUARD_AND_EDITOR_BEGIN\ndef g1():\n return 1\n# G1_GUARD_AND_EDITOR_END\n", encoding="utf-8")
    (rp / "lib/ok_mod.py").write_text("def add(a, b):\n return a + b\n", encoding="utf-8")
    for m in _ha.REQUIRED_MODULES:
        mp = rp / m; mp.parent.mkdir(parents=True, exist_ok=True)
        if not mp.is_file(): mp.write_text("# m\n", encoding="utf-8")
    con = sqlite3.connect(rp / "db/harness_v1.sqlite")
    con.execute("CREATE TABLE IF NOT EXISTS p2_cycle_sessions(session_id TEXT PRIMARY KEY,goal TEXT,status TEXT,mode TEXT,plan_json TEXT,current_step TEXT,created_at REAL,updated_at REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS cycle_sandbox_runs(id INTEGER PRIMARY KEY,ts REAL,cycle_name TEXT,target_path TEXT,status TEXT,refracted INTEGER,promoted INTEGER,refract_notes TEXT,error_summary TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS p2_mode_history(id INTEGER PRIMARY KEY,mode_key TEXT,mode_name TEXT,policy_json TEXT,source TEXT,created_at REAL)")
    con.execute("INSERT INTO p2_mode_history(mode_key,mode_name,policy_json,source,created_at) VALUES('off','3=Offline','{}','t',1.0)")
    con.commit(); con.close()
    raw = b"# leg\n"
    (rp / "backups/legacy_libs/old.py").write_bytes(raw)
    (rp / "backups/legacy_libs/MANIFEST.json").write_text(json.dumps({"archived":[{"name":"old.py","orig":"lib/old.py","bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest(),"ts":1.0}]}), encoding="utf-8")
    return rp

def run_full_loop_tests() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _mk(Path(td))
        assert _ps.scan_syntax_and_ast(rp, use_cache=True)["ok"]
        (rp / "lib/bad_c.py").write_text("def x(\n", encoding="utf-8")
        assert not _ps.scan_syntax_and_ast(rp, use_cache=True)["ok"]
    with tempfile.TemporaryDirectory() as td:
        rp = _mk(Path(td))
        for n, c in [("f1.py","def a()\n return 1\n"),("f2.py","def b()\n return 2\n"),("f3.py","class C()\n pass\n")]:
            (rp / "lib" / n).write_text(c, encoding="utf-8")
        out = _mcd.run_multi_cycle(rp, "repair syntax errors --apply", max_cycles=4, apply=True)
        assert out["overall_verdict"] == "PASS" and out["history"][-1]["err_after"] == 0, out
    with tempfile.TemporaryDirectory() as td:
        rp = _mk(Path(td))
        (rp / "lib/unfix.py").write_text("x=((((\n", encoding="utf-8")
        pl = _mcd.run_multi_cycle(rp, "scan", max_cycles=4, cycle_specs=[{"goal":f"s{i}","steps":[{"action":"write_file","target":"tests/_t.py","content":f"v={i}\n"}]} for i in range(4)])
        assert pl["overall_verdict"] == "PARTIAL" and pl["stop_reason"] == "zero_improvement_plateau" and pl["needs_human_input"], pl
    with tempfile.TemporaryDirectory() as td:
        rp = _mk(Path(td))
        gh = rp / "bin/gharness.py"; h0 = _rep.compute_g1_sha12(gh.read_text(encoding="utf-8"))
        blk = _cs.execute_cycle_spec(rp, {"goal":"g1","steps":[{"action":"patch_anchor","target":"bin/gharness.py","old":"return 1","new":"return 9"}]})
        assert blk["overall_verdict"] == "BLOCKED" and blk["needs_human_input"] and _rep.compute_g1_sha12(gh.read_text(encoding="utf-8")) == h0
        assert _cpl.execute_coding_goal(rp, "repair bin/gharness.py --apply", apply=True)["overall_verdict"] in ("BLOCKED","NEEDS_CLARIFICATION")
    with tempfile.TemporaryDirectory() as td:
        rp = _mk(Path(td)); tgt = rp / "lib/ok_mod.py"; h0 = hashlib.sha256(tgt.read_bytes()).hexdigest()
        assert _cs.execute_cycle_spec(rp, {"goal":"dry","steps":[{"action":"patch_anchor","target":"lib/ok_mod.py","old":"a + b","new":"a - b"}]}, apply=False)["overall_verdict"] == "PASS"
        assert hashlib.sha256(tgt.read_bytes()).hexdigest() == h0
        (rp / "tests/fail_t.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
        rb = _cs.execute_cycle_spec(rp, {"goal":"rb","steps":[{"action":"patch_anchor","target":"lib/ok_mod.py","old":"a + b","new":"a * b"},{"action":"run_python","target":"tests/fail_t.py"}]}, sandbox_first=False, apply=True)
        assert rb["overall_verdict"] == "FAIL" and rb["rolled_back"] and hashlib.sha256(tgt.read_bytes()).hexdigest() == h0
    with tempfile.TemporaryDirectory() as td:
        rp = _mk(Path(td))
        mb, _ = _rce.dispatch_repl_cycle("/cycle spec {bad}", root=rp); assert "ERROR" in mb or "invalid" in mb.lower(), mb
        mc, gc = _rce.dispatch_repl_cycle("/cycle chain scan repo", root=rp); assert gc and gc.get("p3_gate") == "chain"
        assert "Cancelled" in _rce.dispatch_repl_cycle("2", root=rp, pending_gate=gc)[0]
        assert "verdict=PASS" in _rce.dispatch_repl_cycle("1", root=rp, pending_gate=gc)[0]
        sid = _ss.record_cycle_session(rp, "fl", "PASS", "3=Offline", {"ok":True})
        assert any(r["session_id"] == sid for r in _ss.list_recent_sessions(rp, limit=5))
        assert _ha.run_health_audit(rp, run_suite=False, check_exact_g1=False)["green_light_ready"]
        (rp / "lib/s.bak").write_text("# b\n", encoding="utf-8")
        assert not _ha.run_health_audit(rp, run_suite=False, check_exact_g1=False)["gates"]["no_stray_baks"]
        (rp.parent.parent / "_p2_s.py").write_text("x=1\n", encoding="utf-8")
        assert not _ha.run_health_audit(rp, run_suite=False, check_exact_g1=False)["gates"]["no_stray_p2_scripts"]
