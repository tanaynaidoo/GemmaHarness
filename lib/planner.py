from __future__ import annotations
import json
from pathlib import Path
from typing import Any
import reports as reports
import skill_registry as reg

KNOWN_BANKS = {
    "recipes_repair", "gap_rules", "refactor_patterns", "testing_eval",
    "cli_tui", "safety_policies", "debug_rca", "orchestration_dags",
    "sqlite_craft", "ast_analysis",
}

def _root(root: Path | None = None) -> Path:
    return Path(root) if root else Path.home() / "Gemini" / "harness"

def _load_frozen(rp: Path) -> set[str]:
    frozen = {"bin/gharness.py"}
    mp = rp / "config" / "core_manifest.json"
    if mp.is_file():
        try:
            data = json.loads(mp.read_text("utf-8"))
            files = data.get("files", {})
            if isinstance(files, dict):
                frozen.update(str(k) for k in files.keys())
            elif isinstance(files, list):
                for item in files:
                    if isinstance(item, str):
                        frozen.add(item)
                    elif isinstance(item, dict) and item.get("path"):
                        frozen.add(str(item["path"]))
        except (OSError, ValueError):
            pass
    return frozen

def _read_dag_entry(rp: Path, dag_id: str) -> dict[str, Any] | None:
    dp = rp / "state" / "p4" / "skills" / "orchestration_dags.sqlite"
    if not dp.is_file():
        return None
    with reg.open_ro(dp) as c:
        r = c.execute(
            "SELECT id,title,category,severity,tags,body,example,verify_hint FROM entries WHERE id=?",
            (dag_id,),
        ).fetchone()
        return dict(r) if r else None

def plan_goal(goal_query: str, *, target_files: list[str] | None = None,
              tags: list[str] | None = None, limit: int = 4,
              persist: bool = True, source_cycle: str = "plan",
              root: Path | None = None) -> dict[str, Any]:
    rp = _root(root)
    q = (goal_query or "").strip()
    targets = [str(t).strip() for t in (target_files or []) if str(t).strip()]
    frozen = _load_frozen(rp)
    blocked = [t for t in targets if t in frozen]

    dag_hits = reg.search_skill_dbs(q, tags=["dag"], limit=3, root=rp) if q else []
    if not dag_hits:
        res: dict[str, Any] = {
            "goal": q, "impasse": True, "reason": "no_matching_dag",
            "dag": None, "targets": targets, "blocked_targets": blocked,
            "citations": [], "gates": [], "misses": ["orchestration_dags"],
        }
        if persist:
            res["report"] = reports.record_report(
                "impasse",
                f"Planner Impasse: {q[:48] or 'empty_goal'}",
                f"No DAG matched goal query {q!r}; halted without inventing a plan. blocked_targets={blocked}.",
                scope=",".join(targets) or "planner",
                severity="high" if blocked else "medium",
                payload=res, source_cycle=source_cycle, root=rp,
            )
        return res

    top = dag_hits[0]
    dag_entry = _read_dag_entry(rp, top["row_id"]) or {"id": top["row_id"], "title": top["title"], "body": top["snippet"], "verify_hint": ""}
    body_text = f"{dag_entry.get('body','')} {dag_entry.get('example','')}"
    cited_banks = sorted(b for b in KNOWN_BANKS if b in body_text and b != "orchestration_dags")

    ev_hits = reg.search_skill_dbs(q, tags=tags, limit=limit + 2, root=rp)
    citations = [
        {"db_id": h["db_id"], "row_id": h["row_id"], "title": h["title"], "score": round(h["score"], 3)}
        for h in ev_hits if h["db_id"] != "orchestration_dags"
    ][:limit]
    gate_hits = reg.search_skill_dbs("backup approval readonly impasse", tags=["policy", "safety"], limit=3, root=rp)
    gates = [
        {"db_id": h["db_id"], "row_id": h["row_id"], "title": h["title"]}
        for h in gate_hits if h["db_id"] == "safety_policies"
    ]
    misses = []
    if not citations:
        misses.append("evidence_skill_dbs")
    if not gates:
        misses.append("safety_policies")

    res = {
        "goal": q,
        "impasse": bool(blocked),
        "reason": "frozen_target_blocked" if blocked else "",
        "dag": {
            "id": dag_entry["id"],
            "title": dag_entry.get("title", ""),
            "score": round(top["score"], 3),
            "body": dag_entry.get("body", ""),
            "verify_hint": dag_entry.get("verify_hint", ""),
            "referenced_banks": cited_banks,
        },
        "targets": targets,
        "blocked_targets": blocked,
        "citations": citations,
        "gates": gates,
        "misses": misses,
    }
    if persist:
        kind = "impasse" if blocked else "plan"
        sev = "critical" if blocked else "info"
        summary = (
            f"DAG={dag_entry['id']} citations={len(citations)} gates={len(gates)} "
            f"blocked={blocked} misses={misses}."
        )
        res["report"] = reports.record_report(
            kind,
            f"Plan ({dag_entry['id']}): {q[:44]}",
            summary, scope=",".join(targets) or "planner",
            severity=sev, payload=res, source_cycle=source_cycle, root=rp,
        )
    return res
