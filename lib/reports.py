from __future__ import annotations
import hashlib, json, re, sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import skill_registry as reg

KIND_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def reports_db_path(root: Path | None = None) -> Path:
    return reg.state_p4(root) / "reports.sqlite" if hasattr(reg, "state_p4") else (Path(root) if root else Path.home() / "Gemini" / "harness") / "state" / "p4" / "reports.sqlite"

def ensure_reports_db(root: Path | None = None) -> Path:
    dp = reports_db_path(root)
    with reg.open_rw(dp) as c:
        c.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        c.execute("""CREATE TABLE IF NOT EXISTS reports(
            report_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT '',
            severity TEXT NOT NULL DEFAULT 'info',
            summary TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            source_cycle TEXT NOT NULL DEFAULT '',
            sha12 TEXT NOT NULL,
            created_at TEXT NOT NULL)""")
        c.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS reports_fts USING fts5(
            title, summary, scope, kind, content='reports', content_rowid='rowid')""")
        c.execute("""CREATE TRIGGER IF NOT EXISTS r_ai AFTER INSERT ON reports BEGIN
            INSERT INTO reports_fts(rowid,title,summary,scope,kind) VALUES(new.rowid,new.title,new.summary,new.scope,new.kind); END""")
        c.execute("""CREATE TRIGGER IF NOT EXISTS r_ad AFTER DELETE ON reports BEGIN
            INSERT INTO reports_fts(reports_fts,rowid,title,summary,scope,kind) VALUES('delete',old.rowid,old.title,old.summary,old.scope,old.kind); END""")
        c.execute("""CREATE TRIGGER IF NOT EXISTS r_au AFTER UPDATE ON reports BEGIN
            INSERT INTO reports_fts(reports_fts,rowid,title,summary,scope,kind) VALUES('delete',old.rowid,old.title,old.summary,old.scope,old.kind);
            INSERT INTO reports_fts(rowid,title,summary,scope,kind) VALUES(new.rowid,new.title,new.summary,new.scope,new.kind); END""")
        c.execute("INSERT OR IGNORE INTO meta VALUES('schema_version','1')")
    return dp

def record_report(kind: str, title: str, summary: str, *, scope: str = "", severity: str = "info",
                  payload: dict[str, Any] | None = None, source_cycle: str = "",
                  report_id: str | None = None, root: Path | None = None) -> dict[str, Any]:
    if not KIND_RE.match(kind):
        raise ValueError(f"invalid report kind: {kind!r}")
    dp = ensure_reports_db(root)
    pj = json.dumps(payload or {}, sort_keys=True, default=str)
    ts = _now()
    body = f"{kind}\x1f{title}\x1f{scope}\x1f{severity}\x1f{summary}\x1f{pj}\x1f{source_cycle}"
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]
    rid = report_id or f"{kind}_{source_cycle or 'run'}_{sha}"
    with reg.open_rw(dp) as c:
        c.execute("""INSERT INTO reports VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(report_id) DO UPDATE SET kind=excluded.kind, title=excluded.title,
            scope=excluded.scope, severity=excluded.severity, summary=excluded.summary,
            payload_json=excluded.payload_json, source_cycle=excluded.source_cycle,
            sha12=excluded.sha12, created_at=excluded.created_at""",
            (rid, kind, title.strip(), scope.strip(), severity.strip(), summary.strip(), pj, source_cycle.strip(), sha, ts))
    return {"report_id": rid, "sha12": sha, "created_at": ts}

def list_reports(kind: str | None = None, limit: int = 12, root: Path | None = None) -> list[dict[str, Any]]:
    dp = reports_db_path(root)
    if not dp.is_file(): return []
    with reg.open_ro(dp) as c:
        if kind:
            rows = c.execute("SELECT report_id,kind,title,scope,severity,summary,source_cycle,sha12,created_at FROM reports WHERE kind=? ORDER BY created_at DESC, rowid DESC LIMIT ?", (kind, limit)).fetchall()
        else:
            rows = c.execute("SELECT report_id,kind,title,scope,severity,summary,source_cycle,sha12,created_at FROM reports ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

def search_reports(query: str, limit: int = 8, root: Path | None = None) -> list[dict[str, Any]]:
    dp = reports_db_path(root)
    if not dp.is_file() or not query.strip(): return []
    with reg.open_ro(dp) as c:
        try:
            rows = c.execute("""SELECT r.report_id, r.kind, r.title, r.severity, r.summary, r.source_cycle, -bm25(reports_fts) AS score
                FROM reports_fts f JOIN reports r ON r.rowid=f.rowid
                WHERE reports_fts MATCH ? ORDER BY bm25(reports_fts) LIMIT ?""", (query, limit)).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.Error:
            return []

def get_report(report_id: str, root: Path | None = None) -> dict[str, Any] | None:
    dp = reports_db_path(root)
    if not dp.is_file(): return None
    with reg.open_ro(dp) as c:
        r = c.execute("SELECT * FROM reports WHERE report_id=?", (report_id,)).fetchone()
        if not r: return None
        d = dict(r)
        try: d["payload"] = json.loads(d["payload_json"])
        except ValueError: d["payload"] = {}
        return d
