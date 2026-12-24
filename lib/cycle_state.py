from __future__ import annotations
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import skill_registry as reg

DEFAULT_MEM_FLOOR_KB = 256000

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _root(root: Path | None = None) -> Path:
    return Path(root) if root else Path.home() / "Gemini" / "harness"

def state_db_path(root: Path | None = None) -> Path:
    return _root(root) / "state" / "p4" / "cycle_state.sqlite"

def ensure_state_db(root: Path | None = None) -> Path:
    dp = state_db_path(root)
    with reg.open_rw(dp) as c:
        c.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        c.execute("""CREATE TABLE IF NOT EXISTS cycle_runs(
            run_id TEXT PRIMARY KEY, mode TEXT NOT NULL, goal TEXT NOT NULL,
            target_rel TEXT NOT NULL DEFAULT '', dag_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL, impasse_reason TEXT NOT NULL DEFAULT '',
            mem_avail_kb INTEGER NOT NULL DEFAULT 0, report_id TEXT NOT NULL DEFAULT '',
            duration_ms REAL NOT NULL DEFAULT 0.0, started_at TEXT NOT NULL, finished_at TEXT NOT NULL DEFAULT '')""")
        c.execute("""CREATE TABLE IF NOT EXISTS failure_budget(
            sig_hash TEXT PRIMARY KEY, target_rel TEXT NOT NULL, error_sig TEXT NOT NULL,
            fail_count INTEGER NOT NULL DEFAULT 0, last_run_id TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL)""")
        c.execute("INSERT OR IGNORE INTO meta VALUES('schema_version','1')")
    return dp

def read_mem_avail_kb() -> int:
    try:
        for line in Path("/proc/meminfo").read_text("utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0

def sig_hash(target_rel: str, error_sig: str) -> str:
    return hashlib.sha256(f"{target_rel.strip()}\x1f{error_sig.strip()}".encode("utf-8")).hexdigest()[:16]

def start_run(run_id: str, mode: str, goal: str, *, target_rel: str = "",
              mem_avail_kb: int | None = None, root: Path | None = None) -> dict[str, Any]:
    dp = ensure_state_db(root)
    mem = read_mem_avail_kb() if mem_avail_kb is None else int(mem_avail_kb)
    ts = _now()
    with reg.open_rw(dp) as c:
        c.execute("""INSERT INTO cycle_runs(run_id,mode,goal,target_rel,status,mem_avail_kb,started_at)
            VALUES(?,?,?,?,?,?,?)""", (run_id, mode, goal, target_rel, "running", mem, ts))
    return {"run_id": run_id, "mem_avail_kb": mem, "started_at": ts}

def finish_run(run_id: str, status: str, *, dag_id: str = "", impasse_reason: str = "",
               report_id: str = "", duration_ms: float = 0.0, root: Path | None = None) -> None:
    dp = ensure_state_db(root)
    with reg.open_rw(dp) as c:
        c.execute("""UPDATE cycle_runs SET status=?, dag_id=?, impasse_reason=?, report_id=?,
            duration_ms=?, finished_at=? WHERE run_id=?""",
            (status, dag_id, impasse_reason, report_id, float(duration_ms), _now(), run_id))

def record_failure(target_rel: str, error_sig: str, run_id: str = "", root: Path | None = None) -> int:
    dp = ensure_state_db(root)
    sh = sig_hash(target_rel, error_sig)
    with reg.open_rw(dp) as c:
        cur = c.execute("SELECT fail_count FROM failure_budget WHERE sig_hash=?", (sh,)).fetchone()
        cnt = (int(cur["fail_count"]) if cur else 0) + 1
        c.execute("""INSERT INTO failure_budget VALUES(?,?,?,?,?,?)
            ON CONFLICT(sig_hash) DO UPDATE SET fail_count=excluded.fail_count,
            last_run_id=excluded.last_run_id, updated_at=excluded.updated_at""",
            (sh, target_rel, error_sig, cnt, run_id, _now()))
    return cnt

def clear_target_failures(target_rel: str, root: Path | None = None) -> int:
    dp = ensure_state_db(root)
    with reg.open_rw(dp) as c:
        cur = c.execute("DELETE FROM failure_budget WHERE target_rel=?", (target_rel,))
        return int(cur.rowcount or 0)

def max_failures_for_target(target_rel: str, root: Path | None = None) -> int:
    dp = state_db_path(root)
    if not dp.is_file():
        return 0
    with reg.open_ro(dp) as c:
        r = c.execute("SELECT MAX(fail_count) AS m FROM failure_budget WHERE target_rel=?", (target_rel,)).fetchone()
        return int(r["m"]) if r and r["m"] is not None else 0

def check_budget(target_rel: str = "", *, mem_avail_kb: int | None = None,
                 mem_floor_kb: int = DEFAULT_MEM_FLOOR_KB, max_retries: int = 2,
                 root: Path | None = None) -> tuple[bool, str, int]:
    mem = read_mem_avail_kb() if mem_avail_kb is None else int(mem_avail_kb)
    if mem > 0 and mem < mem_floor_kb:
        return False, "low_ram", mem
    if target_rel and max_failures_for_target(target_rel, root=root) >= max_retries:
        return False, "retry_budget_exhausted", mem
    return True, "", mem

def recent_runs(limit: int = 10, root: Path | None = None) -> list[dict[str, Any]]:
    dp = state_db_path(root)
    if not dp.is_file():
        return []
    with reg.open_ro(dp) as c:
        return [dict(r) for r in c.execute(
            "SELECT run_id,mode,goal,target_rel,dag_id,status,impasse_reason,mem_avail_kb,duration_ms,report_id FROM cycle_runs ORDER BY rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()]
