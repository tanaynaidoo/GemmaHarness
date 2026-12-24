from __future__ import annotations
import time, uuid
from pathlib import Path
from typing import Any
import ast_scanner as scanner
import cycle_state as cstate
import pipeline as pipe
import planner as planner
import repo_graph as rgraph
import reports as reports
import tx_apply as tx

def _root(root: Path | None = None) -> Path:
    return Path(root) if root else Path.home() / "Gemini" / "harness"

def _pick_unguided_target(rp: Path, max_retries: int) -> tuple[str, str]:
    frozen = planner._load_frozen(rp)
    gaps = rgraph.top_gaps(root=rp, limit=12)
    for g in gaps:
        gk = str(g.get("gap_key", ""))
        if ":" not in gk:
            continue
        kind, rel = gk.split(":", 1)
        if not rel or rel in frozen:
            continue
        if cstate.max_failures_for_target(rel, root=rp) >= max_retries:
            continue
        goal = f"refactor audit {kind} {rel.replace('/', ' ').replace('.py', '')}"
        return rel, goal
    return "", ""

def _persist_impasse(rp: Path, run_id: str, mode: str, goal: str, target: str,
                     reason: str, extra: dict[str, Any], t0: float, dag_id: str = "") -> dict[str, Any]:
    dur = (time.monotonic() - t0) * 1000.0
    rep = reports.record_report(
        "impasse", f"Cycle Impasse ({reason}): {target or mode}",
        f"run_id={run_id} mode={mode} target={target} reason={reason} goal={goal[:60]}.",
        scope=target or mode, severity="high",
        payload={"run_id": run_id, "mode": mode, "goal": goal, "reason": reason, **extra},
        source_cycle=run_id, root=rp,
    )
    cstate.finish_run(run_id, "impasse", dag_id=dag_id, impasse_reason=reason, report_id=rep["report_id"], duration_ms=dur, root=rp)
    return {"ok": False, "run_id": run_id, "mode": mode, "target": target, "goal": goal,
            "status": "impasse", "impasse": True, "reason": reason, "report": rep, "duration_ms": round(dur, 1)}

def run_cycle(*, mode: str = "instructed", goal: str = "", target_rel: str = "",
              patch: tuple[str, str] | None = None, test_suite: str | None = None,
              apply: bool = False, max_retries: int = 2, mem_avail_kb: int | None = None,
              run_id: str | None = None, root: Path | None = None) -> dict[str, Any]:
    rp = _root(root)
    t0 = time.monotonic()
    rid = run_id or f"cv2_{mode[:3]}_{uuid.uuid4().hex[:8]}"
    if mode not in ("instructed", "unguided"):
        raise ValueError(f"invalid mode: {mode!r}")

    ok_mem, mem_reason, mem_kb = cstate.check_budget("", mem_avail_kb=mem_avail_kb, max_retries=max_retries, root=rp)
    if not ok_mem:
        cstate.start_run(rid, mode, goal or "(halted)", target_rel=target_rel, mem_avail_kb=mem_kb, root=rp)
        return _persist_impasse(rp, rid, mode, goal, target_rel, mem_reason, {"mem_avail_kb": mem_kb}, t0)

    sel_target, sel_goal = target_rel.strip(), goal.strip()
    if mode == "unguided":
        sel_target, sel_goal = _pick_unguided_target(rp, max_retries)
        if not sel_target:
            cstate.start_run(rid, mode, "(no_safe_gap)", mem_avail_kb=mem_kb, root=rp)
            return _persist_impasse(rp, rid, mode, "(no_safe_gap)", "", "no_eligible_gap", {}, t0)

    cstate.start_run(rid, mode, sel_goal, target_rel=sel_target, mem_avail_kb=mem_kb, root=rp)
    ok_b, b_reason, _ = cstate.check_budget(sel_target, mem_avail_kb=mem_kb, max_retries=max_retries, root=rp)
    if not ok_b:
        return _persist_impasse(rp, rid, mode, sel_goal, sel_target, b_reason, {"mem_avail_kb": mem_kb}, t0)

    targets = [sel_target] if sel_target else []
    plan = planner.plan_goal(sel_goal, target_files=targets, persist=False, source_cycle=rid, root=rp)
    dag_id = plan["dag"]["id"] if plan.get("dag") else ""
    if plan.get("impasse"):
        cstate.record_failure(sel_target or "planner", plan["reason"], rid, root=rp)
        return _persist_impasse(rp, rid, mode, sel_goal, sel_target, plan["reason"], {"plan": plan}, t0, dag_id=dag_id)

    ast_info = None
    if sel_target and (rp / sel_target).is_file() and sel_target.endswith(".py"):
        ast_info = scanner.scan_file(rp / sel_target, rp)

    pipe_trace = None
    if hasattr(pipe, "dry_run_pipeline"):
        try:
            pipe_trace = pipe.dry_run_pipeline(sel_goal, root=rp)
        except Exception as e:
            pipe_trace = {"error": f"{type(e).__name__}: {e}"}

    tx_res = None
    promo_res = None
    status = "planned_dry_run"
    if apply and patch and sel_target:
        tx_res = tx.apply_patch_tx(sel_target, patch[0], patch[1], test_suite=test_suite,
                                   tag=rid, source_cycle=rid, persist=False, root=rp)
        if not tx_res["ok"]:
            cstate.record_failure(sel_target, tx_res["status"], rid, root=rp)
            return _persist_impasse(rp, rid, mode, sel_goal, sel_target, tx_res["status"],
                                    {"plan": plan, "ast": ast_info, "tx": tx_res}, t0, dag_id=dag_id)
        cstate.clear_target_failures(sel_target, root=rp)
        status = "applied_verified"
        try:
            import feedback_promote as _fp
            promo_res = _fp.promote_verified_recipes(root=rp, source_cycle=rid, limit=25)
        except Exception as _pe:
            promo_res = {"ok": False, "error": str(_pe)[:160]}

    dur = (time.monotonic() - t0) * 1000.0
    payload = {"run_id": rid, "mode": mode, "goal": sel_goal, "target": sel_target,
               "status": status, "plan": plan, "ast": ast_info, "pipe_ok": bool(pipe_trace and "error" not in pipe_trace),
               "tx": tx_res, "promoted": promo_res, "mem_avail_kb": mem_kb, "duration_ms": round(dur, 1)}
    rep = reports.record_report(
        "cycle_run", f"Cycle v2 {status}: {sel_target or dag_id}",
        f"run_id={rid} mode={mode} status={status} dag={dag_id} cites={len(plan['citations'])} gates={len(plan['gates'])} dur_ms={dur:.1f}.",
        scope=sel_target or mode, severity="info", payload=payload, source_cycle=rid, root=rp,
    )
    cstate.finish_run(rid, status, dag_id=dag_id, report_id=rep["report_id"], duration_ms=dur, root=rp)
    return {"ok": True, "impasse": False, **payload, "report": rep}
