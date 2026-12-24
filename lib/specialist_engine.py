import os
from __future__ import annotations
import json, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_HARNESS_ROOT = Path(__file__).resolve().parent.parent
if not (_HARNESS_ROOT / "lib").exists():
    _HARNESS_ROOT = Path(os.environ.get("GHARNESS_HOME") or Path(__file__).resolve().parent.parent)
for _p in (str(_HARNESS_ROOT / "lib"), str(_HARNESS_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
_DEFAULT_DB = _HARNESS_ROOT / "db" / "harness_v1.sqlite"

_DDL = (
    "CREATE TABLE IF NOT EXISTS specialist_rules("
    "id INTEGER PRIMARY KEY AUTOINCREMENT,rule_key TEXT NOT NULL UNIQUE,"
    "domain TEXT NOT NULL,pattern TEXT NOT NULL,action_code TEXT NOT NULL,"
    "action_summary TEXT NOT NULL,confidence REAL NOT NULL DEFAULT 0.5,"
    "success_count INTEGER NOT NULL DEFAULT 0,fail_count INTEGER NOT NULL DEFAULT 0,"
    "updated_at TEXT NOT NULL);"
    "CREATE TABLE IF NOT EXISTS specialist_impasses("
    "id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT NOT NULL,domain TEXT NOT NULL,"
    "query_or_error TEXT NOT NULL,attempted_rules TEXT NOT NULL DEFAULT '[]',"
    "reason TEXT NOT NULL,needs_phase2_api INTEGER NOT NULL DEFAULT 1,"
    "resolved INTEGER NOT NULL DEFAULT 0);"
)

_SEED_RULES = [
    ("missing_lib_path", "runtime", r"No module named 'lib'", "$ensure_sys_path", "Insert HARNESS_ROOT into sys.path and PYTHONPATH", 0.95),
    ("syntax_warning_escape", "ast", r"invalid escape sequence", "$refract_raw_str", "Convert invalid backslash literal to raw string or doubled backslash", 0.90),
    ("missing_std_import", "ast", r"name '(re|os|sys|json)' is not defined", "$auto_refract_imports", "Insert missing stdlib import at module top via AST pass", 0.92),
    ("raw_tbl_dump_leak", "ui_report", r"tbl:[a-z0-9_]+\[rows=", "$format_offline_honest", "Replace raw SQLite table schema dump with honest plain-English report", 0.95),
    ("orphan_batch_num", "batch", r"\[MATH\]\s*\d+\.\s*=", "$validate_stage_list", "Strip orphan leading stage numbers before batch dispatch", 0.85),
]

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _db(db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else _DEFAULT_DB

def ensure_specialist_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_DDL)
    conn.commit()

def seed_default_rules(db_path: str | Path | None = None) -> int:
    dbp = _db(db_path)
    dbp.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(dbp), timeout=5.0)
    inserted = 0
    try:
        ensure_specialist_schema(conn)
        ts = _now()
        for key, dom, pat, act_code, act_sum, conf in _SEED_RULES:
            cur = conn.execute(
                "INSERT OR IGNORE INTO specialist_rules(rule_key,domain,pattern,action_code,action_summary,confidence,updated_at) VALUES(?,?,?,?,?,?,?)",
                (key, dom, pat, act_code, act_sum, conf, ts),
            )
            inserted += cur.rowcount or 0
        conn.commit()
    finally:
        conn.close()
    return inserted

def recommend_strategy(signal: str, domain: str | None = None, db_path: str | Path | None = None, limit: int = 3) -> list[dict[str, Any]]:
    import re
    dbp = _db(db_path)
    seed_default_rules(dbp)
    conn = sqlite3.connect(str(dbp), timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM specialist_rules " + ("WHERE domain=? " if domain else "") + "ORDER BY (success_count - fail_count) DESC, confidence DESC",
            (domain,) if domain else (),
        ).fetchall()
    finally:
        conn.close()
    hits = []
    sig_low = (signal or "").lower()
    for r in rows:
        pat = r["pattern"]
        matched = False
        try:
            matched = bool(re.search(pat, signal or "", re.IGNORECASE))
        except re.error:
            matched = pat.lower() in sig_low
        if matched:
            hits.append({
                "rule_key": r["rule_key"],
                "domain": r["domain"],
                "action_code": r["action_code"],
                "action_summary": r["action_summary"],
                "score": round(float(r["confidence"]) + 0.1 * (int(r["success_count"]) - int(r["fail_count"])), 3),
            })
            if len(hits) >= limit:
                break
    return hits

def record_rule_outcome(rule_key: str, success: bool, db_path: str | Path | None = None) -> bool:
    dbp = _db(db_path)
    seed_default_rules(dbp)
    conn = sqlite3.connect(str(dbp), timeout=5.0)
    try:
        col = "success_count" if success else "fail_count"
        cur = conn.execute(f"UPDATE specialist_rules SET {col} = {col} + 1, updated_at = ? WHERE rule_key = ?", (_now(), rule_key))
        conn.commit()
        return (cur.rowcount or 0) > 0
    finally:
        conn.close()

def log_impasse(domain: str, query_or_error: str, attempted_rules: list[str], reason: str, needs_phase2_api: bool = True, db_path: str | Path | None = None) -> int:
    dbp = _db(db_path)
    dbp.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(dbp), timeout=5.0)
    try:
        ensure_specialist_schema(conn)
        cur = conn.execute(
            "INSERT INTO specialist_impasses(ts,domain,query_or_error,attempted_rules,reason,needs_phase2_api) VALUES(?,?,?,?,?,?)",
            (_now(), domain[:64], query_or_error[:500], json.dumps(attempted_rules), reason[:400], 1 if needs_phase2_api else 0),
        )
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()

def harvest_sqlite_telemetry(db_path: str | Path | None = None) -> dict[str, Any]:
    dbp = _db(db_path)
    if not dbp.exists():
        return {"ok": False, "error": "db_missing"}
    conn = sqlite3.connect(str(dbp), timeout=5.0)
    summary: dict[str, Any] = {"ok": True, "tables": {}}
    try:
        ensure_specialist_schema(conn)
        for tbl in ("parser_token_traces", "cycle_sandbox_runs", "batch_guard_events", "specialist_rules", "specialist_impasses"):
            exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
            if not exists:
                continue
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            summary["tables"][tbl] = {"rows": int(cnt), "cols": cols}
    finally:
        conn.close()
    return summary

def run_self_tests(tmp_dir: str | Path | None = None) -> dict[str, Any]:
    import tempfile as _tf
    passed = []
    def _run(td: Path) -> None:
        dbp = td / "sp.sqlite"
        n1 = seed_default_rules(dbp)
        assert n1 == len(_SEED_RULES) and seed_default_rules(dbp) == 0
        passed.append("t1_seed")
        hits = recommend_strategy("ModuleNotFoundError: No module named 'lib'", db_path=dbp)
        assert hits and hits[0]["rule_key"] == "missing_lib_path"
        passed.append("t2_match")
        assert record_rule_outcome("missing_lib_path", True, db_path=dbp)
        hits2 = recommend_strategy("No module named 'lib'", db_path=dbp)
        assert hits2[0]["score"] > hits[0]["score"]
        passed.append("t3_learn")
        imp_id = log_impasse("ast", "unknown macro crash", ["missing_std_import"], "offline rules exhausted", True, db_path=dbp)
        assert imp_id >= 1
        passed.append("t4_impasse")
        tel = harvest_sqlite_telemetry(db_path=dbp)
        assert tel["ok"] and tel["tables"]["specialist_rules"]["rows"] == len(_SEED_RULES)
        passed.append("t5_telemetry")
    if tmp_dir is not None:
        _run(Path(tmp_dir))
    else:
        with _tf.TemporaryDirectory(prefix="p1_sp_") as d:
            _run(Path(d))
    return {"ok": len(passed) == 5, "passed": len(passed), "total": 5, "details": passed}
