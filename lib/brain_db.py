"""SQLite brain DB (SHA-12 seed versioning, preserves live playbook stats)."""
from __future__ import annotations
import hashlib, json, sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import brain_ddl as _ddl, brain_seeds as seeds, engine_config as cfg

DDL = _ddl.DDL

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

_SHA = hashlib.sha256(json.dumps(
    [seeds.INTENT_SEEDS, seeds.LEXICON_SEEDS, seeds.ACTION_SEEDS, seeds.PLAYBOOK_SEEDS],
    sort_keys=True, separators=(",", ":"),
).encode("utf-8")).hexdigest()[:12]

def seed_sha12() -> str:
    return _SHA

def connect(root: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(str(cfg.brain_db_path(root)), timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con

def _fresh(root: Path | None) -> bool:
    if not cfg.brain_db_path(root).is_file():
        return False
    try:
        with connect(root) as c:
            r = c.execute("SELECT value FROM meta WHERE key='brain_seeds_sha12'").fetchone()
            return bool(r and r[0] == _SHA)
    except Exception:
        return False

def ensure_db(root: Path | None = None) -> bool:
    if _fresh(root):
        return False
    init_db(root, force=True)
    return True

def _up(c: sqlite3.Connection, tbl: str, pk: str, cols: tuple[str, ...], vals: tuple[Any, ...], extra: str = "") -> None:
    upd = ",".join(f"{k}=excluded.{k}" for k in cols)
    tail = f",{extra}" if extra else ""
    c.execute(f"INSERT INTO {tbl} VALUES ({','.join('?' * len(vals))}{tail}) ON CONFLICT({pk}) DO UPDATE SET {upd}", vals)

def init_db(root: Path | None = None, force: bool = False) -> dict[str, Any]:
    ref = False
    if force or not _fresh(root):
        now = utc_now()
        with connect(root) as c:
            c.executescript(DDL)
            c.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?, ?)", (str(cfg.SCHEMA_VERSION), now))
            c.execute("INSERT OR REPLACE INTO meta VALUES ('engine_id', ?, ?)", (cfg.ENGINE_ID, now))
            c.execute("INSERT OR REPLACE INTO meta VALUES ('v2_version', ?, ?)", (cfg.VERSION, now))
            for it in seeds.INTENT_SEEDS:
                _up(c, "intents", "intent", ("description","triggers_json","default_risk","requires_approval","priority"),
                    (it[0], it[1], json.dumps(it[2]), it[3], it[4], it[5]))
            for lx in seeds.LEXICON_SEEDS:
                _up(c, "lexicon", "term", ("intent","weight","role"), lx)
            for ac in seeds.ACTION_SEEDS:
                _up(c, "action_knowledge", "action", ("summary","safety_class","contract_json","rollback_rule","timeout_s"),
                    (ac[0], ac[1], ac[2], json.dumps(ac[3]), ac[4], ac[5]))
            for pb in seeds.PLAYBOOK_SEEDS:
                # Preserve live prior_conf, runs_ok, runs_fail across seed refreshes
                _up(c, "playbooks", "playbook_id", ("intent","title","summary","steps_json","checks_json","risk_level","requires_approval"),
                    (pb[0], pb[1], pb[2], pb[3], json.dumps(pb[4]), json.dumps(pb[5]), pb[6], pb[7], pb[8]), "0,0")
            c.execute("INSERT OR REPLACE INTO meta VALUES ('brain_seeds_sha12', ?, ?)", (_SHA, now))
        ref = True
    st = db_stats(root); st["refreshed"] = ref; st["seed_sha12"] = _SHA
    return st

def db_stats(root: Path | None = None) -> dict[str, Any]:
    p = cfg.brain_db_path(root)
    if not p.is_file():
        return {"exists": False, "path": str(p)}
    tabs = ("intents","lexicon","action_knowledge","playbooks","repo_files","repo_symbols",
            "thoughts","impasse_log","capability_gaps","feedback","cycle_runs","cycle_steps")
    with connect(root) as c:
        counts = {t: int(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tabs}
        integ = c.execute("PRAGMA quick_check").fetchone()[0]
    return {"exists": True, "path": str(p), "bytes": p.stat().st_size, "integrity": integ, "counts": counts}

def maintain_db(root: Path | None = None) -> dict[str, Any]:
    init_db(root); p = cfg.brain_db_path(root); before = p.stat().st_size
    with connect(root) as c:
        integ = c.execute("PRAGMA integrity_check").fetchone()[0]
        c.execute("PRAGMA optimize"); c.commit()
    con2 = sqlite3.connect(str(p), timeout=5)
    try: con2.execute("VACUUM")
    finally: con2.close()
    st = db_stats(root); st["bytes_before"] = before; st["integrity_ok"] = (integ == "ok")
    return st

def record_feedback(playbook_id: str, outcome: str, note: str = "", root: Path | None = None) -> dict[str, Any]:
    ensure_db(root); out = outcome.strip().lower()
    delta = 0.04 if out in ("pass", "approved", "ok") else (-0.12 if out in ("fail", "rejected") else 0.0)
    with connect(root) as c:
        r = c.execute("SELECT prior_conf, runs_ok, runs_fail FROM playbooks WHERE playbook_id=?", (playbook_id,)).fetchone()
        if not r: return {"ok": False, "error": f"unknown playbook {playbook_id}"}
        nc = max(0.10, min(0.99, round(float(r["prior_conf"]) + delta, 3)))
        rok = int(r["runs_ok"]) + (1 if delta > 0 else 0)
        rfl = int(r["runs_fail"]) + (1 if delta < 0 else 0)
        c.execute("UPDATE playbooks SET prior_conf=?, runs_ok=?, runs_fail=? WHERE playbook_id=?", (nc, rok, rfl, playbook_id))
        c.execute("INSERT INTO feedback(created_at,playbook_id,outcome,delta,note) VALUES (?,?,?,?,?)",
                    (utc_now(), playbook_id, out, delta, note[:240]))
    return {"ok": True, "playbook_id": playbook_id, "new_conf": nc, "runs_ok": rok, "runs_fail": rfl}
