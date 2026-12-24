"""Phase 3 Cycle Run & Honest Macro Reporting Engine."""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _reports_dir(root: str | Path) -> Path:
    d = Path(root).expanduser().resolve() / "state" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _scan_metrics(scan: dict[str, Any] | None) -> dict[str, Any]:
    s = scan or {}
    syn = s.get("syntax") or {}
    lnt = s.get("lint") or {}
    hyg = s.get("hygiene") or {}
    sm = hyg.get("self_model") or {}
    frz = s.get("frozen") or {}
    return {
        "frozen_ok": frz.get("ok"),
        "ast_total": int(syn.get("total", 0)),
        "ast_ok": int(syn.get("ok_count", 0)),
        "ast_errors": len(syn.get("errors") or []),
        "lint_issues": int(lnt.get("issue_count", 0)),
        "bak_count": int(hyg.get("bak_count", 0)),
        "orphan_count": len(sm.get("orphan_libs") or []),
        "module_count": int(sm.get("module_count", 0)),
    }


def evaluate_criteria(
    criteria: list[str],
    scan_before: dict[str, Any] | None,
    scan_after: dict[str, Any] | None,
    groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    mb = _scan_metrics(scan_before)
    ma = _scan_metrics(scan_after or scan_before)
    failed_g = [g for g in groups if str(g.get("status", "")).upper() in ("FAIL", "ERROR", "BLOCKED")]
    results: list[dict[str, Any]] = []
    for crit in (criteria or ["Zero AST errors & frozen region intact"]):
        low = crit.lower()
        if "frozen" in low:
            ok = ma["frozen_ok"] is True
            results.append({"criterion": crit, "status": "PASS" if ok else "FAIL", "evidence": f"frozen_ok={ma['frozen_ok']}"})
        elif "ast" in low or "syntax" in low:
            ok = ma["ast_errors"] == 0 and ma["ast_total"] > 0
            results.append({"criterion": crit, "status": "PASS" if ok else "FAIL", "evidence": f"ast={ma['ast_ok']}/{ma['ast_total']} err={ma['ast_errors']}"})
        elif "lint" in low or "undefined" in low:
            ok = ma["lint_issues"] <= mb["lint_issues"] and ma["lint_issues"] == 0
            st = "PASS" if ok else ("PARTIAL" if ma["lint_issues"] < mb["lint_issues"] else "FAIL")
            results.append({"criterion": crit, "status": st, "evidence": f"lint {mb['lint_issues']}->{ma['lint_issues']}"})
        elif "bak" in low or "hygiene" in low or "clean" in low:
            ok = ma["bak_count"] == 0
            st = "PASS" if ok else ("PARTIAL" if ma["bak_count"] < mb["bak_count"] else "FAIL")
            results.append({"criterion": crit, "status": st, "evidence": f"bak {mb['bak_count']}->{ma['bak_count']}"})
        else:
            ok = (len(failed_g) == 0) and (ma["ast_errors"] == 0) and bool(groups)
            st = "PASS" if ok else ("PARTIAL" if groups and len(failed_g) < len(groups) else "FAIL")
            results.append({"criterion": crit, "status": st, "evidence": f"groups_ok={len(groups)-len(failed_g)}/{len(groups)} ast_err={ma['ast_errors']}"})
    return results


def build_cycle_report(
    root: str | Path,
    run_id: str,
    goal: str,
    *,
    success_criteria: list[str] | None = None,
    mode: str = "offline",
    budget_groups: int = 1,
    scan_before: dict[str, Any] | None = None,
    scan_after: dict[str, Any] | None = None,
    groups: list[dict[str, Any]] | None = None,
    verified_improvements: list[str] | None = None,
    failures_and_rollbacks: list[str] | None = None,
    needs_human_input: list[str] | None = None,
    proposed_next_groups: list[str] | None = None,
) -> dict[str, Any]:
    g_list = list(groups or [])
    c_list = list(success_criteria or ["Frozen G1 intact", "Zero AST/py_compile errors", "All executed groups clean"])
    crit_res = evaluate_criteria(c_list, scan_before, scan_after, g_list)
    statuses = {c["status"] for c in crit_res}
    fails = list(failures_and_rollbacks or [])
    if not statuses or "FAIL" in statuses:
        verdict = "FAIL" if (not g_list or all(c["status"] == "FAIL" for c in crit_res)) else "PARTIAL"
    elif "PARTIAL" in statuses or fails:
        verdict = "PARTIAL"
    else:
        verdict = "PASS"

    report: dict[str, Any] = {
        "schema": "p3_cycle_report_v1",
        "run_id": run_id,
        "created_at": _now_iso(),
        "goal": goal,
        "mode": mode,
        "budget_groups": int(budget_groups),
        "completed_groups": len(g_list),
        "overall_verdict": verdict,
        "metrics_before": _scan_metrics(scan_before),
        "metrics_after": _scan_metrics(scan_after or scan_before),
        "criteria_results": crit_res,
        "groups": g_list,
        "verified_improvements": list(verified_improvements or []),
        "failures_and_rollbacks": fails,
        "needs_human_input": list(needs_human_input or []),
        "proposed_next_groups": list(proposed_next_groups or []),
    }
    return report


def format_cycle_report_md(report: dict[str, Any]) -> str:
    r = report
    mb, ma = r.get("metrics_before") or {}, r.get("metrics_after") or {}
    lines = [
        f"# Cycle Report: {r.get('run_id', '?')} [{r.get('overall_verdict', '?')}]",
        f"- Created: {r.get('created_at', '')} | Mode: {r.get('mode', '')} | Groups: {r.get('completed_groups', 0)}/{r.get('budget_groups', 0)}",
        f"- Goal: {r.get('goal', '')}",
        "",
        "## Criteria Verdict",
    ]
    for c in r.get("criteria_results") or []:
        lines.append(f"- [{c.get('status')}] {c.get('criterion')} ({c.get('evidence')})")
    lines += [
        "",
        "## Scan Delta",
        f"- AST: {mb.get('ast_ok')}/{mb.get('ast_total')} (err={mb.get('ast_errors')}) -> {ma.get('ast_ok')}/{ma.get('ast_total')} (err={ma.get('ast_errors')})",
        f"- Lint Issues: {mb.get('lint_issues')} -> {ma.get('lint_issues')} | .bak Files: {mb.get('bak_count')} -> {ma.get('bak_count')} | Orphans: {mb.get('orphan_count')} -> {ma.get('orphan_count')} | Frozen OK: {ma.get('frozen_ok')}",
        "",
        "## Verified Improvements",
    ]
    imps = r.get("verified_improvements") or []
    lines.extend([f"- {x}" for x in imps] if imps else ["- None verified in this run."])
    lines += ["", "## Honest Failures & Rollbacks"]
    fails = r.get("failures_and_rollbacks") or []
    lines.extend([f"- {x}" for x in fails] if fails else ["- None."])
    lines += ["", "## Needs Human Input"]
    hum = r.get("needs_human_input") or []
    lines.extend([f"- {x}" for x in hum] if hum else ["- None."])
    lines += ["", "## Proposed Next Steps"]
    nxt = r.get("proposed_next_groups") or []
    lines.extend([f"- {x}" for x in nxt] if nxt else ["- Run follow-up scan or mark goal complete."])
    return "\n".join(lines) + "\n"


def save_cycle_report(root: str | Path, report: dict[str, Any]) -> dict[str, str]:
    rdir = _reports_dir(root)
    rid = str(report.get("run_id") or "run_unknown")
    md = format_cycle_report_md(report)
    jdata = json.dumps(report, indent=1)
    for name, content in ((f"{rid}.json", jdata), ("latest.json", jdata), (f"{rid}.md", md), ("latest.md", md)):
        dst = rdir / name
        tmp = dst.with_suffix(dst.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(dst)
    return {"json_path": str(rdir / f"{rid}.json"), "md_path": str(rdir / f"{rid}.md")}


def load_report(root: str | Path, run_id: str = "latest") -> dict[str, Any] | None:
    p = _reports_dir(root) / f"{run_id}.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def list_reports(root: str | Path, limit: int = 15) -> list[dict[str, Any]]:
    rdir = _reports_dir(root)
    out: list[dict[str, Any]] = []
    for p in sorted(rdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name == "latest.json":
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "run_id": d.get("run_id"),
                "verdict": d.get("overall_verdict"),
                "groups": f"{d.get('completed_groups', 0)}/{d.get('budget_groups', 0)}",
                "goal": str(d.get("goal", ""))[:70],
                "created_at": d.get("created_at", ""),
            })
        except Exception:
            continue
        if len(out) >= limit:
            break
    return out
