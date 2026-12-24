"""Phase 3 SQLite session & sandbox run persistence (schema-safe writer/reader)."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any


def _ensure_tables(con: sqlite3.Connection) -> None:
    con.execute(
        "CREATE TABLE IF NOT EXISTS p2_cycle_sessions ("
        "session_id TEXT PRIMARY KEY, goal TEXT, status TEXT, mode TEXT, "
        "plan_json TEXT, current_step TEXT, created_at REAL, updated_at REAL)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS cycle_sandbox_runs ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, cycle_name TEXT, target_path TEXT, "
        "status TEXT, refracted INTEGER, promoted INTEGER, refract_notes TEXT, error_summary TEXT)"
    )


def record_cycle_session(root: str | Path, goal: str, status: str, mode: str, plan: dict[str, Any], step: str = "done") -> str:
    rp = Path(root).expanduser().resolve()
    dbp = rp / "db" / "harness_v1.sqlite"
    dbp.parent.mkdir(parents=True, exist_ok=True)
    sid = f"p3_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    now = time.time()
    con = sqlite3.connect(dbp)
    try:
        _ensure_tables(con)
        cols = {str(r[1]) for r in con.execute("PRAGMA table_info(p2_cycle_sessions)").fetchall()}
        vals = {
            "session_id": sid, "goal": goal[:240], "status": status[:40], "mode": mode[:40],
            "plan_json": json.dumps(plan, ensure_ascii=False)[:12000],
            "current_step": step[:64], "created_at": now, "updated_at": now,
        }
        use_cols = [k for k in vals if k in cols]
        if use_cols:
            ph = ", ".join("?" for _ in use_cols)
            con.execute(f"INSERT INTO p2_cycle_sessions ({', '.join(use_cols)}) VALUES ({ph})", [vals[k] for k in use_cols])
        con.commit()
        return sid
    finally:
        con.close()


def record_sandbox_result(root: str | Path, cycle_name: str, target_path: str, status: str, promoted: bool, notes: str = "", error_summary: str = "") -> None:
    rp = Path(root).expanduser().resolve()
    dbp = rp / "db" / "harness_v1.sqlite"
    dbp.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(dbp)
    try:
        _ensure_tables(con)
        cols = {str(r[1]) for r in con.execute("PRAGMA table_info(cycle_sandbox_runs)").fetchall()}
        vals = {
            "ts": time.time(), "cycle_name": cycle_name[:80], "target_path": target_path[:180],
            "status": status[:40], "refracted": 0, "promoted": 1 if promoted else 0,
            "refract_notes": notes[:200], "error_summary": error_summary[:300],
        }
        use_cols = [k for k in vals if k in cols]
        if use_cols:
            ph = ", ".join("?" for _ in use_cols)
            con.execute(f"INSERT INTO cycle_sandbox_runs ({', '.join(use_cols)}) VALUES ({ph})", [vals[k] for k in use_cols])
        con.commit()
    finally:
        con.close()


def list_recent_sessions(root: str | Path, limit: int = 5) -> list[dict[str, Any]]:
    rp = Path(root).expanduser().resolve()
    dbp = rp / "db" / "harness_v1.sqlite"
    if not dbp.is_file():
        return []
    con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
    try:
        cols = {str(r[1]) for r in con.execute("PRAGMA table_info(p2_cycle_sessions)").fetchall()}
        if "session_id" not in cols:
            return []
        ord_col = "updated_at" if "updated_at" in cols else "rowid"
        rows = con.execute(f"SELECT session_id, goal, status, mode FROM p2_cycle_sessions ORDER BY {ord_col} DESC LIMIT ?", (int(limit),)).fetchall()
        return [{"session_id": r[0], "goal": r[1], "status": r[2], "mode": r[3]} for r in rows]
    finally:
        con.close()
