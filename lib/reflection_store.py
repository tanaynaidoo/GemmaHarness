"""Phase 3 SQLite + Self-Model + Cycle-Report reflection store (schema-safe read-only grounding)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import repo_self_model as _sm


def _ro_connect(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.is_file():
        return None
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def _cols(cur: sqlite3.Cursor, table: str) -> set[str]:
    return {str(r[1]) for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}


def _pick(cols: set[str], *cands: str) -> str | None:
    return next((c for c in cands if c in cols), None)


def query_sqlite_reflection(root: Path, query: str = "") -> dict[str, Any]:
    con = _ro_connect(root / "db" / "harness_v1.sqlite")
    if con is None:
        return {"available": False, "tables": [], "open_impasses": [], "recent_plans": [], "recent_sandbox": [], "symbol_hits": [], "latest_mode": "3=Offline"}
    try:
        cur = con.cursor()
        tables = sorted(str(r[0]) for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
        ts = set(tables)

        open_imp: list[dict[str, Any]] = []
        if "g14_impasses" in ts:
            ic = _cols(cur, "g14_impasses")
            cid = _pick(ic, "id", "impasse_id") or "rowid"
            ct = _pick(ic, "task_summary", "task", "goal", "summary") or "''"
            cr = _pick(ic, "reason", "error", "message") or "''"
            cq = _pick(ic, "questions", "clarification") or "''"
            wh = "WHERE resolved=0 OR resolved IS NULL" if "resolved" in ic else ""
            for r in cur.execute(f"SELECT {cid}, {ct}, {cr}, {cq} FROM g14_impasses {wh} ORDER BY {cid} DESC LIMIT 5"):
                open_imp.append({"id": r[0], "task": str(r[1] or "")[:80], "reason": str(r[2] or "")[:100], "questions": str(r[3] or "")[:80]})

        plans: list[dict[str, Any]] = []
        if "g20_group_plans" in ts:
            pc = _cols(cur, "g20_group_plans")
            co = _pick(pc, "id", "rowid") or "rowid"
            cg = _pick(pc, "group_id", "plan_id", "id") or "rowid"
            cgl = _pick(pc, "goal", "summary", "title") or "''"
            cn = _pick(pc, "honesty_note", "notes", "status") or "''"
            for r in cur.execute(f"SELECT {cg}, {cgl}, {cn} FROM g20_group_plans ORDER BY {co} DESC LIMIT 4"):
                plans.append({"group_id": r[0], "goal": str(r[1] or "")[:80], "honesty_note": str(r[2] or "")[:60]})

        sb: list[dict[str, Any]] = []
        if "cycle_sandbox_runs" in ts:
            sc = _cols(cur, "cycle_sandbox_runs")
            co = _pick(sc, "id", "rowid") or "rowid"
            cc = _pick(sc, "cycle_name", "run_id", "cycle_id") or "''"
            ctg = _pick(sc, "target_path", "target", "path") or "''"
            cst = _pick(sc, "status", "verdict") or "''"
            cpr = _pick(sc, "promoted") or "0"
            for r in cur.execute(f"SELECT {cc}, {ctg}, {cst}, {cpr} FROM cycle_sandbox_runs ORDER BY {co} DESC LIMIT 4"):
                sb.append({"cycle": r[0], "target": r[1], "status": r[2], "promoted": bool(r[3])})

        latest_mode = "3=Offline"
        if "p2_mode_history" in ts:
            mc = _cols(cur, "p2_mode_history")
            co = _pick(mc, "id", "ts", "created_at", "rowid") or "rowid"
            cm = _pick(mc, "mode_label", "mode_name", "mode", "label", "new_mode", "to_mode", "value")
            if cm:
                row = cur.execute(f"SELECT {cm} FROM p2_mode_history ORDER BY {co} DESC LIMIT 1").fetchone()
                if row and row[0] is not None:
                    latest_mode = str(row[0])

        sym_hits: list[dict[str, Any]] = []
        toks = [t for t in str(query or "").replace(".", " ").split() if len(t) >= 3][:4]
        if "code_symbols" in ts and toks:
            cc = _cols(cur, "code_symbols")
            cf = _pick(cc, "file_path", "path", "module")
            cst = _pick(cc, "symbol_type", "kind") or "'sym'"
            csn = _pick(cc, "symbol_name", "name")
            cln = _pick(cc, "line_start", "lineno", "line") or "0"
            if cf and csn:
                lk = f"%{toks[0]}%"
                for r in cur.execute(f"SELECT {cf}, {cst}, {csn}, {cln} FROM code_symbols WHERE {csn} LIKE ? OR {cf} LIKE ? LIMIT 8", (lk, lk)):
                    sym_hits.append({"file": r[0], "type": r[1], "name": r[2], "line": r[3]})

        return {"available": True, "tables": tables, "open_impasses": open_imp, "recent_plans": plans, "recent_sandbox": sb, "latest_mode": latest_mode, "symbol_hits": sym_hits}
    finally:
        con.close()


def build_reflection_packet(root: str | Path, query: str = "") -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    sql = query_sqlite_reflection(rp, query=query)
    sm = _sm.build_repo_self_model(rp)
    lj = rp / "state" / "reports" / "latest.json"
    latest_rep: dict[str, Any] = {}
    if lj.is_file():
        try:
            d = json.loads(lj.read_text(encoding="utf-8"))
            latest_rep = {
                "run_id": d.get("run_id"),
                "verdict": d.get("overall_verdict"),
                "goal": d.get("goal"),
                "metrics_after": d.get("metrics_after"),
                "next_steps": d.get("proposed_next_steps", [])[:4],
                "needs_human_input": d.get("needs_human_input", [])[:4],
            }
        except Exception:
            latest_rep = {}
    return {
        "root": str(rp),
        "mode": sql.get("latest_mode", "3=Offline"),
        "sqlite": sql,
        "self_model": {
            "module_count": sm.get("module_count", 0),
            "edge_count": sm.get("edge_count", 0),
            "orphan_count": len(sm.get("orphan_libs", [])),
            "orphan_libs": sm.get("orphan_libs", [])[:8],
            "top_hubs": sm.get("top_hubs", [])[:5],
        },
        "latest_report": latest_rep,
    }
