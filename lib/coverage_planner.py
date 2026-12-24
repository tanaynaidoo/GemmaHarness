"""Coverage planner: groups gaps per target, reports true AST counts & import-based test coverage."""
from __future__ import annotations
import ast
from pathlib import Path
from typing import Any
import approval_queue as aq, brain_db as db, payload_guard as pg
import test_coverage as tc, engine_config as cfg

_SEV_W = {"critical": 4, "high": 3, "medium": 2, "low": 1}

def _ast_summary(fp: Path) -> dict[str, Any]:
    if not fp.is_file():
        return {"exists": False, "lines": 0, "total_functions": 0, "total_classes": 0, "functions": [], "classes": []}
    try:
        src = fp.read_text("utf-8", "replace")
        tree = ast.parse(src)
    except Exception as exc:
        return {"exists": True, "syntax_ok": False, "error": str(exc)[:120],
                "total_functions": 0, "total_classes": 0, "functions": [], "classes": []}
    funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]
    clss = [n.name for n in tree.body if isinstance(n, ast.ClassDef) and not n.name.startswith("_")]
    return {
        "exists": True, "syntax_ok": True, "lines": len(src.splitlines()),
        "total_functions": len(funcs), "total_classes": len(clss),
        "functions": funcs[:12], "classes": clss[:8],
    }

def _extract_rel(gap_key: str) -> str:
    return gap_key.split(":", 1)[1].strip() if ":" in gap_key else ""

def rank_gaps(limit: int = 8, include_protected: bool = False, skip_import_covered: bool = True,
              root: Path | None = None) -> list[dict[str, Any]]:
    rp = cfg.repo_root(root)
    if not cfg.brain_db_path(rp).is_file():
        return []
    cov = tc.build_coverage_map(rp)
    with db.connect(rp) as c:
        ex = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "capability_gaps" not in ex:
            return []
        rows = [dict(r) for r in c.execute("SELECT * FROM capability_gaps WHERE status='proposed'").fetchall()]
    out = []
    for r in rows:
        rel = _extract_rel(r["gap_key"])
        if skip_import_covered and r["gap_key"].startswith("untested:") and rel in cov:
            continue
        prot, why = pg.is_protected(rel, root=rp) if rel else (False, "")
        if prot and not include_protected:
            continue
        out.append({
            "gap_key": r["gap_key"], "category": r["category"], "severity": r["severity"],
            "score": float(r["score"]), "target": rel, "protected": prot, "protect_reason": why,
            "covered_by": cov.get(rel, []), "suggested_build": r["suggested_build"],
        })
    out.sort(key=lambda x: (-_SEV_W.get(x["severity"], 0), -x["score"], x["gap_key"]))
    return out[:max(1, int(limit))]

def plan_top_gaps(limit: int = 5, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    ranked = rank_gaps(limit=50, include_protected=False, skip_import_covered=True, root=rp)
    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for g in ranked:
        key = g["target"] or g["gap_key"]
        if key not in grouped:
            if len(order) >= max(1, int(limit)):
                continue
            order.append(key)
            rel = g["target"]
            info = _ast_summary(rp / rel) if rel else {"exists": False, "total_functions": 0, "total_classes": 0, "functions": [], "classes": []}
            stem = Path(rel).stem if rel else "gap"
            has_cov = bool(g["category"] == "coverage" and rel)
            grouped[key] = {
                "target": rel, "gap_keys": [g["gap_key"]], "categories": [g["category"]],
                "severity": g["severity"], "score": g["score"], "covered_by": g["covered_by"],
                "test_target": f"tests/test_cov_{stem}.py" if has_cov else "",
                "ast": info, "action": "draft_unit_tests" if has_cov else "refactor_or_review",
                "requires_approval": True,
            }
        else:
            cur = grouped[key]
            cur["gap_keys"].append(g["gap_key"])
            if g["category"] not in cur["categories"]:
                cur["categories"].append(g["category"])
            if _SEV_W.get(g["severity"], 0) > _SEV_W.get(cur["severity"], 0):
                cur["severity"] = g["severity"]
            if g["score"] > cur["score"]:
                cur["score"] = g["score"]
            if g["category"] == "coverage" and not cur["test_target"] and g["target"]:
                cur["test_target"] = f"tests/test_cov_{Path(g['target']).stem}.py"
                cur["action"] = "draft_unit_tests"
    plans = [grouped[k] for k in order]
    return {"engine": cfg.ENGINE_ID, "count": len(plans), "plans": plans}

def queue_coverage_plan(gap_key: str, run_id: str = "cov_q34", root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    rel = _extract_rel(gap_key)
    prot, why = pg.is_protected(rel, root=rp) if rel else (False, "")
    if prot:
        return {"ok": False, "status": "BLOCKED_PROTECTED", "reason": why, "target": rel}
    info = _ast_summary(rp / rel) if rel else {"exists": False}
    if not info.get("exists"):
        return {"ok": False, "status": "TARGET_MISSING", "target": rel}
    stem = Path(rel).stem
    q = aq.enqueue(
        run_id, 1, "draft_unit_tests", f"tests/test_cov_{stem}.py",
        f"gap={gap_key} funcs={info.get('total_functions', 0)} lines={info.get('lines', 0)}",
        rollback_rule="delete draft test file",
        payload={"gap_key": gap_key, "target": rel, "ast": info, "writes_code": True},
        root=rp,
    )
    return {"ok": True, "status": "AWAITING_APPROVAL", "queued": q}
