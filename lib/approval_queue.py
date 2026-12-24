"""Durable human-approval queue for mutating Cycle 2.0 actions (no autonomous writes)."""
from __future__ import annotations
import json, uuid
from pathlib import Path
from typing import Any
import brain_db as db, engine_config as cfg

AQ_DDL = """CREATE TABLE IF NOT EXISTS approval_queue (
 approval_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, step_seq INTEGER NOT NULL,
 action TEXT NOT NULL, target TEXT NOT NULL, reason TEXT NOT NULL,
 rollback_rule TEXT NOT NULL, payload_json TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
 decided_at TEXT NOT NULL DEFAULT '', decision_note TEXT NOT NULL DEFAULT '');"""

def init_queue(root: Path | None = None) -> None:
    rp = cfg.repo_root(root); db.init_db(rp)
    with db.connect(rp) as con:
        con.executescript(AQ_DDL)

def enqueue(run_id: str, step_seq: int, action: str, target: str, reason: str,
            rollback_rule: str = "restore_backup", payload: dict[str, Any] | None = None,
            root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); init_queue(rp)
    aid = f"ap_{uuid.uuid4().hex[:10]}"; now = db.utc_now()
    with db.connect(rp) as con:
        con.execute("INSERT INTO approval_queue VALUES (?,?,?,?,?,?,?,?,'pending',?,'','')",
                    (aid, str(run_id), int(step_seq), str(action), str(target),
                     str(reason)[:240], str(rollback_rule), json.dumps(payload or {}), now))
    return {"approval_id": aid, "run_id": run_id, "step_seq": int(step_seq),
            "action": action, "target": target, "status": "pending"}

def list_pending(limit: int = 20, root: Path | None = None) -> list[dict[str, Any]]:
    rp = cfg.repo_root(root); init_queue(rp)
    with db.connect(rp) as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM approval_queue WHERE status='pending' ORDER BY created_at ASC LIMIT ?",
            (int(limit),)).fetchall()]

def decide(approval_id: str, status: str, note: str = "", root: Path | None = None) -> dict[str, Any]:
    st = str(status).strip().lower()
    if st not in ("approved", "rejected", "consumed"):
        raise ValueError(f"invalid status: {status}")
    rp = cfg.repo_root(root); init_queue(rp); now = db.utc_now()
    with db.connect(rp) as con:
        cur = con.execute("UPDATE approval_queue SET status=?, decided_at=?, decision_note=? WHERE approval_id=?",
                          (st, now, str(note)[:240], str(approval_id)))
        if cur.rowcount == 0:
            return {"ok": False, "approval_id": approval_id, "error": "not_found"}
    return {"ok": True, "approval_id": approval_id, "status": st, "decided_at": now}

def get_item(approval_id: str, root: Path | None = None) -> dict[str, Any] | None:
    rp = cfg.repo_root(root); init_queue(rp)
    with db.connect(rp) as con:
        r = con.execute("SELECT * FROM approval_queue WHERE approval_id=?", (str(approval_id),)).fetchone()
        return dict(r) if r else None

def is_approved(approval_id: str, root: Path | None = None) -> bool:
    it = get_item(approval_id, root=root)
    return bool(it and it["status"] == "approved")
