"""Phase 3 bounded multi-cycle driver with rollback-streak, plateau, and clarification guardrails."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cycle_planner as _cpl
import cycle_spec as _cs
import repo_scanners as _ps
import cycle_session_store as _ss


def run_multi_cycle(
    root: str | Path,
    goal: str = "verify and repair repo",
    cycle_specs: list[dict[str, Any]] | None = None,
    max_cycles: int = 4,
    apply: bool = False,
    sandbox_first: bool = True,
) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    budget = max(1, min(12, int(max_cycles)))
    history: list[dict[str, Any]] = []
    verdict = "PASS"
    stop_reason = "completed"
    needs_human: list[str] = []
    prev_err_count: int | None = None
    no_improve_streak = 0

    for idx in range(1, budget + 1):
        before = _ps.run_full_repo_scan(rp, use_cache=True)
        err_before = len(before.get("syntax", {}).get("errors", []))

        if cycle_specs is not None:
            if idx - 1 >= len(cycle_specs):
                stop_reason = "all_specs_completed"
                break
            res = _cs.execute_cycle_spec(rp, cycle_specs[idx - 1], sandbox_first=sandbox_first, apply=apply)
            plan_status = "SPEC"
            questions = list(res.get("needs_human_input", []))
        else:
            out = _cpl.execute_coding_goal(rp, goal, apply=apply, sandbox_first=sandbox_first)
            plan_status = out["plan"]["status"]
            res = out.get("execution") or {"overall_verdict": out["overall_verdict"], "rolled_back": False, "needs_human_input": out.get("needs_human_input", [])}
            questions = list(out.get("needs_human_input", []))

        after = _ps.run_full_repo_scan(rp, use_cache=True)
        err_after = len(after.get("syntax", {}).get("errors", []))
        c_verdict = str(res.get("overall_verdict", "FAIL"))

        history.append({
            "cycle": idx,
            "plan_status": plan_status,
            "verdict": c_verdict,
            "rolled_back": bool(res.get("rolled_back")),
            "err_before": err_before,
            "err_after": err_after,
        })

        if c_verdict in ("BLOCKED", "NEEDS_CLARIFICATION"):
            verdict = c_verdict
            stop_reason = c_verdict.lower()
            needs_human.extend(questions)
            break
        if res.get("rolled_back") or c_verdict == "FAIL":
            verdict = "FAIL"
            stop_reason = "rollback_or_failure"
            needs_human.extend(questions)
            break
        if err_after == 0 and cycle_specs is None and (plan_status == "NO_OP" or err_before == 0 or c_verdict == "PASS"):
            verdict = "PASS"
            stop_reason = "clean_pass"
            break
        if prev_err_count is not None and err_after >= prev_err_count and err_after > 0:
            no_improve_streak += 1
            if no_improve_streak >= 2:
                verdict = "PARTIAL"
                stop_reason = "zero_improvement_plateau"
                needs_human.append(f"Stopped after {idx} cycles: syntax errors remained at {err_after}.")
                break
        else:
            no_improve_streak = 0
        prev_err_count = err_after

    summary = {
        "overall_verdict": verdict,
        "goal": goal,
        "cycles_run": len(history),
        "max_cycles": budget,
        "stop_reason": stop_reason,
        "needs_human_input": needs_human,
        "history": history,
    }
    try:
        sid = _ss.record_cycle_session(rp, f"chain:{goal[:180]}", verdict, "3=Offline", {"cycles": len(history), "stop_reason": stop_reason}, step=stop_reason)
        summary["session_id"] = sid
    except Exception:
        pass
    rep_dir = rp / "state" / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    (rep_dir / "latest_multi_cycle.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
