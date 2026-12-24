"""Cycle 2.0 read-only built-in step executors, planner & transcript storage (fast)."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
import brain_db as db, error_seeds as es, repo_graph as graph, engine_config as cfg

DEFAULT_READONLY_STEPS = [
    {"action":"seal_check","target":"config/core_manifest.json","writes_code":False},
    {"action":"db_integrity","target":"state/p4/brain.sqlite","writes_code":False},
    {"action":"error_kb_check","target":"error_signatures+coding_patterns","writes_code":False},
    {"action":"gap_scan","target":"repo_graph","writes_code":False},
]

def cycles_dir(rp: Path) -> Path:
    d = cfg.p4_dir(rp) / "cycles"; d.mkdir(parents=True, exist_ok=True); return d

def builtin_readonly(s: dict[str, Any], strat: str, rp: Path, pre: dict[str, Any] | None = None) -> tuple[bool, str, dict[str, Any]]:
    a = s["action"]
    if a == "seal_check":
        g = pre if pre is not None else cfg.guard_v1_and_g1(rp)
        ok = bool(g.get("ok"))
        return ok, ("" if ok else f"seal mismatch bad={g.get('v1_bad')}"), g
    if a == "db_integrity":
        with db.connect(rp) as con:
            chk = con.execute("PRAGMA quick_check").fetchone()[0]
        ok = chk == "ok"
        return ok, ("" if ok else f"sqlite3.OperationalError quick_check={chk}"), {"quick_check": chk}
    if a == "error_kb_check":
        c = es.ensure_error_kb(rp)
        ok = c["error_signatures"] >= 12 and c["coding_patterns"] >= 12
        return ok, ("" if ok else f"no such table / missing rows={c}"), c
    if a in ("gap_scan", "ast_scan"):
        r = graph.scan_and_index(rp); ok = int(r.get("syntax_bad", 0)) == 0
        return ok, ("" if ok else f"SyntaxError syntax_bad={r.get('syntax_bad')}"), r
    if a == "self_model_check":
        import self_model as sm; rep = sm.build_self_model(rp, guard_cache=pre)
        return True, "", {"readiness": rep["readiness_score"], "deductions": len(rep["deductions"])}
    return False, f"No built-in read-only executor for action={a}", {}

def plan_cycle(goal: str, steps: list[dict[str, Any]] | None = None, root: Path | None = None) -> dict[str, Any]:
    raw = list(steps) if steps is not None else [dict(x) for x in DEFAULT_READONLY_STEPS]
    norm = [{"seq": i, "action": str(s.get("action") or "noop"), "target": str(s.get("target") or "harness"),
             "writes_code": bool(s.get("writes_code", False)), "strategy": str(s.get("strategy") or "primary"),
             "rollback_rule": str(s.get("rollback_rule") or ("restore_backup" if s.get("writes_code") else "none"))}
            for i, s in enumerate(raw, 1)]
    return {"engine": cfg.ENGINE_ID, "goal": goal, "step_count": len(norm),
            "requires_approval": any(x["writes_code"] for x in norm), "steps": norm}

def save_run(rp: Path, rid: str, goal: str, mode: str, status: str, conf: float, tr: dict[str, Any], rows: list[dict[str, Any]]) -> Path:
    with db.connect(rp) as con:
        con.execute("INSERT OR REPLACE INTO cycle_runs VALUES (?,?,?,?,?,?,?)",
            (rid, db.utc_now(), goal, mode, status, round(conf, 3), json.dumps({
                "preflight_ok": tr["preflight"]["ok"], "steps_total": len(rows),
                "impasses": len(tr["impasses"]), "retries": tr["total_retries"]})))
        for sr in rows:
            con.execute("INSERT INTO cycle_steps(run_id,seq,action,target,status,confidence_after,detail_json) VALUES (?,?,?,?,?,?,?)",
                (rid, sr["seq"], sr["action"], sr["target"], sr["status"], round(sr["confidence_after"], 3), json.dumps(sr["detail"])))
    jp = cycles_dir(rp) / f"{rid}.json"; jp.write_text(json.dumps(tr, indent=2), "utf-8"); return jp
