"""Phase 3 multi-cycle driver & plateau/guardrail isolated tests."""
from __future__ import annotations

import tempfile
from pathlib import Path

import multi_cycle_driver as mcd


def _make_fake(base: Path) -> Path:
    for d in ("bin", "lib", "tests", "db", "state/reports"):
        (base / d).mkdir(parents=True, exist_ok=True)
    (base / "bin" / "gharness.py").write_text("# G1_GUARD_AND_EDITOR_BEGIN\ndef ok():\n    return 1\n# G1_GUARD_AND_EDITOR_END\n", encoding="utf-8")
    (base / "lib" / "good.py").write_text("def g():\n    return 2\n", encoding="utf-8")
    return base


def run_tests() -> None:
    with tempfile.TemporaryDirectory() as td:
        rp = _make_fake(Path(td))
        (rp / "lib" / "bad1.py").write_text("def f1()\n    return 1\n", encoding="utf-8")
        out = mcd.run_multi_cycle(rp, "repair syntax errors --apply", max_cycles=3, apply=True)
        assert out["overall_verdict"] == "PASS" and out["cycles_run"] >= 1
        assert (rp / "state" / "reports" / "latest_multi_cycle.json").is_file()

        blk = mcd.run_multi_cycle(rp, "chain g1", cycle_specs=[
            {"goal": "g1", "steps": [{"action": "patch_anchor", "target": "bin/gharness.py", "old": "return 1", "new": "return 2"}]}
        ])
        assert blk["overall_verdict"] == "BLOCKED" and blk["needs_human_input"]

        (rp / "lib" / "unfix.py").write_text("x = ((((\n", encoding="utf-8")
        plat = mcd.run_multi_cycle(rp, "scan repo", max_cycles=4, cycle_specs=[
            {"goal": "s1", "steps": [{"action": "write_file", "target": "tests/_tmp.py", "content": "a = 1\n"}]},
            {"goal": "s2", "steps": [{"action": "write_file", "target": "tests/_tmp.py", "content": "a = 2\n"}]},
            {"goal": "s3", "steps": [{"action": "write_file", "target": "tests/_tmp.py", "content": "a = 3\n"}]},
            {"goal": "s4", "steps": [{"action": "write_file", "target": "tests/_tmp.py", "content": "a = 4\n"}]},
        ])
        assert plat["overall_verdict"] == "PARTIAL" and plat["stop_reason"] == "zero_improvement_plateau"
