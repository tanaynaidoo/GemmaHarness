"""Phase 3 REPL /cycle extensions & health audit end-to-end tests."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path

import health_audit as _ha
import repl_cycle_ext as _rce


def _setup_full_fake(base: Path) -> Path:
    rp = base / "Gemini" / "harness"
    for d in ("bin", "lib", "tests", "db", "state/reports", "backups/legacy_libs"):
        (rp / d).mkdir(parents=True, exist_ok=True)
    (rp / "bin" / "gharness.py").write_text(
        "# G1_GUARD_AND_EDITOR_BEGIN\ndef g1():\n    return 1\n# G1_GUARD_AND_EDITOR_END\n",
        encoding="utf-8",
    )
    for mod in _ha.REQUIRED_MODULES:
        (rp / mod).parent.mkdir(parents=True, exist_ok=True)
        (rp / mod).write_text("# mod\n", encoding="utf-8")
    con = sqlite3.connect(rp / "db" / "harness_v1.sqlite")
    con.execute("CREATE TABLE p2_cycle_sessions (session_id TEXT PRIMARY KEY, goal TEXT, status TEXT, mode TEXT, plan_json TEXT, current_step TEXT, created_at REAL, updated_at REAL)")
    con.execute("CREATE TABLE cycle_sandbox_runs (id INTEGER PRIMARY KEY, ts REAL, cycle_name TEXT, target_path TEXT, status TEXT, refracted INTEGER, promoted INTEGER, refract_notes TEXT, error_summary TEXT)")
    con.execute("CREATE TABLE p2_mode_history (id INTEGER PRIMARY KEY, mode_key TEXT, mode_name TEXT, policy_json TEXT, source TEXT, created_at REAL)")
    con.execute("INSERT INTO p2_mode_history (mode_key, mode_name, policy_json, source, created_at) VALUES ('offline', '3=Offline', '{}', 'test', 1.0)")
    con.commit()
    con.close()
    raw = b"# legacy\n"
    (rp / "backups" / "legacy_libs" / "old.py").write_bytes(raw)
    man = {"archived": [{"name": "old.py", "orig": "lib/old.py", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "ts": 1.0}]}
    (rp / "backups" / "legacy_libs" / "MANIFEST.json").write_text(json.dumps(man), encoding="utf-8")
    return rp


def run_e2e_tests() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _setup_full_fake(Path(td))

        # 1. REPL reflect & plan & unclear prompt
        m1, g1 = _rce.dispatch_repl_cycle("/cycle reflect", root=rp)
        assert "mode=3=Offline" in m1 and g1 is None, m1
        m2, g2 = _rce.dispatch_repl_cycle("/cycle plan repair syntax errors", root=rp)
        assert "status=NO_OP" in m2 and g2 is None, m2
        m3, _ = _rce.dispatch_repl_cycle("/cycle plan hello", root=rp)
        assert "NEEDS_CLARIFICATION" in m3, m3

        # 2. REPL chain dry-run gate -> cancel ('2') and confirm ('1')
        mc, gc = _rce.dispatch_repl_cycle("/cycle chain scan repo", root=rp)
        assert gc is not None and gc.get("p3_gate") == "chain" and "Reply 1" in mc, (mc, gc)
        mc_no, gc_no = _rce.dispatch_repl_cycle("2", root=rp, pending_gate=gc)
        assert "Cancelled" in mc_no and gc_no is None
        mc_ok, gc_ok = _rce.dispatch_repl_cycle("1", root=rp, pending_gate=gc)
        assert "verdict=PASS" in mc_ok and gc_ok is None

        # 3. REPL p3report reflects multi-cycle JSON
        mr, _ = _rce.dispatch_repl_cycle("/cycle p3report", root=rp)
        assert "multi_cycle: verdict=PASS" in mr, mr

        # 4. Health audit clean vs dirty detection
        clean = _ha.run_health_audit(rp, run_suite=False, check_exact_g1=False)
        assert clean["green_light_ready"] is True, clean
        (rp / "lib" / "bad_e2e.py").write_text("def broken(\n", encoding="utf-8")
        dirty = _ha.run_health_audit(rp, run_suite=False, check_exact_g1=False)
        assert dirty["green_light_ready"] is False and dirty["gates"]["syntax_zero"] is False, dirty
