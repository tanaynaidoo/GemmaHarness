"""Phase 3 isolated regression suite."""
from __future__ import annotations

import json, sqlite3, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import ast_repairs as rep
import cycle_planner as cpl
import cycle_spec as cs
import nl_intent as nli
import reflection_store as rfs
import repo_scanners as ps
import cycle_session_store as ss


def _make_fake_repo(base: Path) -> Path:
    for d in ("bin", "lib", "tests", "db", "state/reports"):
        (base / d).mkdir(parents=True, exist_ok=True)
    (base / "bin" / "gharness.py").write_text("# G1_GUARD_AND_EDITOR_BEGIN\ndef protected_fn():\n    return 1\n# G1_GUARD_AND_EDITOR_END\n", encoding="utf-8")
    (base / "lib" / "sample_mod.py").write_text("def add_one(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    return base


def test_ast_repairs_ctrl() -> None:
    assert rep.find_bad_ctrl_bytes(b"print('\x1b[K')") == []
    assert len(rep.find_bad_ctrl_bytes(b"bad\x07byte")) == 1
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "broken.py"
        p.write_text("def f()\n    import sqlite3\n    return sqlite3.sqlite_version\n", encoding="utf-8")
        chg, notes = rep.try_deterministic_repair(p, undef_names=["sqlite3"])
        assert chg and "colon_L1" in notes and p.read_text(encoding="utf-8").startswith("import sqlite3\n")


def test_cycle_spec_sandbox_rb() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _make_fake_repo(Path(td))
        r_ok = cs.execute_cycle_spec(rp, {"goal": "promote", "steps": [
            {"action": "patch_anchor", "target": "lib/sample_mod.py", "old": "x + 1", "new": "x + 2"},
            {"action": "write_file", "target": "tests/_t.py", "content": "import sample_mod\nassert sample_mod.add_one(3) == 5\n"},
            {"action": "run_python", "target": "tests/_t.py"},
            {"action": "remove_file", "target": "tests/_t.py"},
            {"action": "scan_repo"},
        ]}, sandbox_first=True, apply=True)
        assert r_ok["overall_verdict"] == "PASS" and r_ok["sandbox_ok"] and not r_ok["rolled_back"]

        r_g1 = cs.execute_cycle_spec(rp, {"goal": "g1", "steps": [{"action": "patch_anchor", "target": "bin/gharness.py", "old": "return 1", "new": "return 2"}]})
        assert r_g1["overall_verdict"] == "BLOCKED" and r_g1["needs_human_input"]

        bef = (rp / "lib" / "sample_mod.py").read_bytes()
        r_rb = cs.execute_cycle_spec(rp, {"goal": "rb", "steps": [
            {"action": "patch_anchor", "target": "lib/sample_mod.py", "old": "x + 2", "new": "x + 99"},
            {"action": "write_file", "target": "tests/_f.py", "content": "import sample_mod\nassert sample_mod.add_one(1) == 3\n"},
            {"action": "run_python", "target": "tests/_f.py"},
        ]}, sandbox_first=False, apply=True)
        assert r_rb["overall_verdict"] == "FAIL" and r_rb["rolled_back"] and (rp / "lib" / "sample_mod.py").read_bytes() == bef


def test_scanner_cache() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _make_fake_repo(Path(td))
        s1 = ps.scan_syntax_and_ast(rp, use_cache=True)
        assert s1["ok"] and (rp / "state" / "syntax_cache.json").is_file()
        s2 = ps.scan_syntax_and_ast(rp, use_cache=True)
        assert s2["ok"] and s2["ok_count"] == s1["ok_count"]
        (rp / "lib" / "sample_mod.py").write_text("def broken(\n", encoding="utf-8")
        s3 = ps.scan_syntax_and_ast(rp, use_cache=True)
        assert not s3["ok"] and len(s3["errors"]) == 1, s3


def test_nl_intent_and_reflect() -> None:
    p1 = nli.parse_coding_intent("audit impasses in lib/cycle_spec.py 4 groups --apply")
    assert p1["intent"] == "audit" and "lib/cycle_spec.py" in p1["files"] and p1["budget_groups"] == 4 and p1["apply"] and not p1["needs_clarification"]
    p2 = nli.parse_coding_intent("hello there")
    assert p2["intent"] == "unclear" and p2["needs_clarification"] and p2["clarification_questions"]

    with tempfile.TemporaryDirectory() as td:
        rp = _make_fake_repo(Path(td))
        con = sqlite3.connect(rp / "db" / "harness_v1.sqlite")
        con.execute("CREATE TABLE g14_impasses (id INTEGER PRIMARY KEY, task_summary TEXT, reason TEXT, questions TEXT, resolved INTEGER)")
        con.execute("INSERT INTO g14_impasses VALUES (1, 't', 'HTTP 429', 'q?', 0)")
        con.execute("CREATE TABLE p2_mode_history (id INTEGER PRIMARY KEY, mode_name TEXT)")
        con.execute("INSERT INTO p2_mode_history VALUES (1, '3=Offline')")
        con.commit(); con.close()
        (rp / "state" / "reports" / "latest.json").write_text(json.dumps({"run_id": "r1", "overall_verdict": "PASS", "goal": "g"}), encoding="utf-8")
        pkt = rfs.build_reflection_packet(rp, query="sample_mod")
        assert pkt["sqlite"]["available"] and pkt["mode"] == "3=Offline" and pkt["latest_report"]["verdict"] == "PASS"


def test_cycle_planner_repair() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _make_fake_repo(Path(td))
        assert cpl.execute_coding_goal(rp, "hello")["overall_verdict"] == "NEEDS_CLARIFICATION"
        assert cpl.plan_coding_goal(rp, "repair syntax errors")["status"] == "NO_OP"
        (rp / "lib" / "bad_mod.py").write_text("def ok()\n    return 7\n", encoding="utf-8")
        res = cpl.execute_coding_goal(rp, "repair syntax errors in lib/bad_mod.py --apply", apply=True)
        assert res["overall_verdict"] == "PASS"


def test_session_store() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _make_fake_repo(Path(td))
        sid = ss.record_cycle_session(rp, "fix parser", "PASS", "3=Offline", {"steps": [{"action": "scan_repo"}]})
        ss.record_sandbox_result(rp, "p3_test", "lib/sample_mod.py", "PROMOTED", True, notes="ok")
        rows = ss.list_recent_sessions(rp, limit=3)
        assert len(rows) == 1 and rows[0]["session_id"] == sid and rows[0]["status"] == "PASS"


def main() -> int:
    t0 = time.monotonic()
    tests = [
        test_ast_repairs_ctrl,
        test_cycle_spec_sandbox_rb,
        test_scanner_cache,
        test_nl_intent_and_reflect,
        test_cycle_planner_repair,
        test_session_store,
    ]
    for fn in tests:
        fn()
    import test_multi_cycle as tmc
    import test_stress as tps
    import test_e2e_gates as te2e
    import test_full_loop as tfl
    tmc.run_tests()
    tps.run_stress_tests()
    te2e.run_e2e_tests()
    tfl.run_full_loop_tests()
    tot = len(tests) + 4
    import subprocess as _b21_sp
    _b21_r = _b21_sp.run([sys.executable, str(Path(__file__).resolve().parent / 'test_batch_ui.py')], capture_output=True, text=True, timeout=10)
    assert _b21_r.returncode == 0 and 'BATCH_UI_TESTS_ALL_PASS' in _b21_r.stdout, (_b21_r.stdout + _b21_r.stderr)
    print(f"P3_SUITE_PASS {tot}/{tot} in {(time.monotonic() - t0) * 1000:.0f}ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
