"""Modular SQLite skill-bank registry & low-RAM read-only FTS5 router."""
from __future__ import annotations
import contextlib, hashlib, json, re, sqlite3
from datetime import datetime, timezone
from pathlib import Path
import engine_config as cfg

REG_DDL = (
    "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT,updated_at TEXT);"
    "CREATE TABLE IF NOT EXISTS db_catalog(db_id TEXT PRIMARY KEY,rel_path TEXT UNIQUE,domain TEXT,"
    "summary TEXT,capabilities_json TEXT,read_only_default INTEGER DEFAULT 1,fts_table TEXT DEFAULT '',"
    "search_table TEXT DEFAULT '',id_col TEXT DEFAULT '',title_col TEXT DEFAULT '',body_col TEXT DEFAULT '',"
    "schema_version INTEGER DEFAULT 1,row_count INTEGER DEFAULT 0,bytes INTEGER DEFAULT 0,"
    "content_sha12 TEXT DEFAULT '',status TEXT DEFAULT 'active',updated_at TEXT);"
    "CREATE TABLE IF NOT EXISTS db_tags(db_id TEXT,tag TEXT,PRIMARY KEY(db_id,tag));"
)

def _now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def registry_path(root=None): return cfg.p4_dir(cfg.repo_root(root)) / "db_registry.sqlite"
def skills_dir(root=None): return cfg.p4_dir(cfg.repo_root(root)) / "skills"

@contextlib.contextmanager
def open_ro(p):
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=3); c.row_factory = sqlite3.Row
    try: yield c
    finally: c.close()

@contextlib.contextmanager
def open_rw(p):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=5); c.row_factory = sqlite3.Row
    try: c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=NORMAL"); c.execute("PRAGMA busy_timeout=3000"); yield c; c.commit()
    finally: c.close()

def ensure_registry(root=None):
    p = registry_path(root)
    with open_rw(p) as c:
        c.executescript(REG_DDL); c.execute("INSERT OR REPLACE INTO meta VALUES('schema_version','1',?)", (_now(),))
    return p

def _stats(p):
    if not p.is_file(): return 0, 0, ""
    tot, h = 0, hashlib.sha256()
    with open_ro(p) as c:
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            if t.startswith("sqlite_") or "_fts" in t: continue
            try: n = int(c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
            except sqlite3.Error: n = 0
            tot += n; h.update(f"{t}:{n};".encode())
            if 0 < n <= 2000:
                try:
                    for r in c.execute(f'SELECT * FROM "{t}" ORDER BY 1'):
                        h.update(repr(r).encode("utf-8", "replace")); h.update(b"\n")
                except sqlite3.Error:
                    pass
            elif n > 2000:
                try:
                    for q in (f'SELECT * FROM "{t}" ORDER BY 1 LIMIT 5', f'SELECT * FROM "{t}" ORDER BY 1 DESC LIMIT 5'):
                        for r in c.execute(q):
                            h.update(repr(r).encode("utf-8", "replace")); h.update(b"\n")
                except sqlite3.Error:
                    pass
    return tot, p.stat().st_size, h.hexdigest()[:12]

def register_db(db_id, rel_path, domain, summary, caps, tags, fts=("","","","",""), status="active", schema_version=1, root=None):
    rp = cfg.repo_root(root); ensure_registry(rp); rc, sz, sha = _stats(rp / rel_path); now = _now()
    with open_rw(registry_path(rp)) as c:
        c.execute("INSERT OR REPLACE INTO db_catalog VALUES(?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?)",
                  (db_id, rel_path, domain, summary, json.dumps(sorted(set(caps))), *fts, schema_version, rc, sz, sha, status, now))
        c.execute("DELETE FROM db_tags WHERE db_id=?", (db_id,))
        for t in sorted({x.strip().lower() for x in tags if x.strip()}): c.execute("INSERT OR REPLACE INTO db_tags VALUES(?,?)", (db_id, t))
    return {"db_id": db_id, "rows": rc, "bytes": sz, "sha12": sha}

def sync_core_dbs(root=None):
    rp = cfg.repo_root(root)
    sp = (("brain","state/p4/brain.sqlite","core","Intents,playbooks,symbols,gaps",["playbooks","symbols","gaps"],["core","brain","symbols","gaps"],"active"),
          ("test_ledger","state/p4/test_ledger.sqlite","qa","Suite results,timing",["suite_results"],["core","tests","qa","ledger"],"active"),
          ("harness_v1_legacy","db/harness_v1.sqlite","legacy","Legacy v1 rules/history (ro)",["legacy_rules"],["legacy","readonly"],"legacy_ro"))
    return [register_db(i,r,d,s,k,tg,status=st,root=rp) for i,r,d,s,k,tg,st in sp if (rp/r).is_file()]

def list_dbs(root=None, include_legacy=True):
    ensure_registry(root)
    q = "SELECT * FROM db_catalog" + ("" if include_legacy else " WHERE status='active'") + " ORDER BY db_id"
    with open_ro(registry_path(root)) as c: return [dict(r) for r in c.execute(q).fetchall()]

def select_dbs_for_tags(tags, root=None):
    ensure_registry(root); nt = sorted({t.strip().lower() for t in tags if t.strip()})
    if not nt: return list_dbs(root, include_legacy=False)
    ph = ",".join("?"*len(nt))
    q = f"SELECT c.* FROM db_catalog c JOIN db_tags t ON c.db_id=t.db_id WHERE c.status='active' AND t.tag IN({ph}) GROUP BY c.db_id ORDER BY COUNT(*) DESC,c.db_id"
    with open_ro(registry_path(root)) as c: return [dict(r) for r in c.execute(q, nt).fetchall()]

def search_skill_dbs(query, tags=None, limit=8, root=None):
    rp = cfg.repo_root(root)
    toks = list(dict.fromkeys(t for t in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(t) >= 2))[:12]
    if not toks: return []
    fq, hits = " OR ".join(toks), []
    for d in (select_dbs_for_tags(tags, rp) if tags else list_dbs(rp, include_legacy=False)):
        ft, st, ic, tc, bc, dp = d["fts_table"], d["search_table"], d["id_col"], d["title_col"], d["body_col"], rp / d["rel_path"]
        if not (ft and st and ic and tc and dp.is_file()): continue
        try:
            with open_ro(dp) as c:
                q = f'SELECT s."{ic}" row_id,s."{tc}" title,s."{bc}" snippet,bm25("{ft}") rank FROM "{ft}" JOIN "{st}" s ON s.rowid="{ft}".rowid WHERE "{ft}" MATCH ? ORDER BY rank LIMIT ?'
                for r in c.execute(q, (fq, int(limit))).fetchall():
                    hits.append({"db_id": d["db_id"], "table": st, "row_id": r["row_id"], "title": r["title"],
                                 "snippet": str(r["snippet"] or "")[:140], "score": round(-float(r["rank"]), 4)})
        except sqlite3.Error: continue
    return sorted(hits, key=lambda h: h["score"], reverse=True)[:int(limit)]
