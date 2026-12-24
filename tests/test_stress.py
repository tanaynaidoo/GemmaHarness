"""Phase 3 isolated multi-file & rollback stress tests."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import cycle_spec as _cs
import multi_cycle_driver as _mcd


def _fake_repo(base: Path) -> Path:
    for d in ("bin", "lib", "tests", "db", "state/reports"):
        (base / d).mkdir(parents=True, exist_ok=True)
    (base / "bin" / "gharness.py").write_text(
        "# G1_GUARD_AND_EDITOR_BEGIN\ndef g1():\n    return 1\n# G1_GUARD_AND_EDITOR_END\n",
        encoding="utf-8",
    )
    (base / "lib" / "base_mod.py").write_text("def ok():\n    return 10\n", encoding="utf-8")
    return base


def run_stress_tests() -> None:
    # 1. Multi-file syntax repair -> PASS with err_after == 0
    with tempfile.TemporaryDirectory() as td:
        rp = _fake_repo(Path(td))
        (rp / "lib" / "m1.py").write_text("def a()\n    return 1\n", encoding="utf-8")
        (rp / "lib" / "m2.py").write_text("class B\n    pass\n", encoding="utf-8")
        out = _mcd.run_multi_cycle(rp, "repair syntax errors --apply", max_cycles=4, apply=True)
        assert out["overall_verdict"] == "PASS", out
        assert out["history"][-1]["err_after"] == 0, out

    # 2a. Sandbox failure aborts before live mutation -> sha256 identical
    with tempfile.TemporaryDirectory() as td:
        rp = _fake_repo(Path(td))
        tgt = rp / "lib" / "base_mod.py"
        h0 = hashlib.sha256(tgt.read_bytes()).hexdigest()
        (rp / "tests" / "fail_t.py").write_text("raise SystemExit(2)\n", encoding="utf-8")
        spec = {
            "goal": "edit then fail test",
            "steps": [
                {"action": "patch_anchor", "target": "lib/base_mod.py", "old": "return 10", "new": "return 99"},
                {"action": "run_python", "target": "tests/fail_t.py"},
            ],
        }
        sb_res = _cs.execute_cycle_spec(rp, spec, sandbox_first=True, apply=True)
        assert sb_res["overall_verdict"] == "FAIL" and sb_res["sandbox_ok"] is False, sb_res
        assert hashlib.sha256(tgt.read_bytes()).hexdigest() == h0

        # 2b. Live apply failure triggers byte-exact snapshot rollback
        rb_res = _cs.execute_cycle_spec(rp, spec, sandbox_first=False, apply=True)
        assert rb_res["overall_verdict"] == "FAIL" and rb_res["rolled_back"] is True, rb_res
        assert hashlib.sha256(tgt.read_bytes()).hexdigest() == h0

    # 3. Sandbox dry-run (apply=False) leaves target untouched byte-for-byte
    with tempfile.TemporaryDirectory() as td:
        rp = _fake_repo(Path(td))
        (rp / "lib" / "m1.py").write_text("def a()\n    return 1\n", encoding="utf-8")
        h0 = hashlib.sha256((rp / "lib" / "m1.py").read_bytes()).hexdigest()
        res = _cs.execute_cycle_spec(
            rp,
            {"goal": "dry repair", "steps": [{"action": "ast_repair", "target": "lib/m1.py"}, {"action": "scan_repo"}]},
            sandbox_first=True,
            apply=False,
        )
        assert res["overall_verdict"] == "PASS" and res["sandbox_ok"] is True, res
        assert "sandbox_dry_run_passed" in res.get("verified_improvements", []), res
        assert hashlib.sha256((rp / "lib" / "m1.py").read_bytes()).hexdigest() == h0
