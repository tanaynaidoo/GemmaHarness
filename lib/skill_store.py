"""Generic SQLite-first skill bank store (Phase 4)."""
import hashlib, re, sqlite3, time
from pathlib import Path

BANK_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
_C = ("id","title","category","severity","tags","signal_kind","signal_pattern","body","example","verify_hint","source")
_D = {"category":"general","severity":"info","source":"p4_core"}
_T = "entries_fts"
_F = "id,title,category,tags,signal_pattern,body,example"
DDL = (
"CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);"
"CREATE TABLE IF NOT EXISTS entries(id TEXT PRIMARY KEY,title TEXT NOT NULL,category TEXT NOT NULL,"
"severity TEXT DEFAULT 'info',tags TEXT DEFAULT '',signal_kind TEXT DEFAULT '',signal_pattern TEXT DEFAULT '',"
"body TEXT NOT NULL,example TEXT DEFAULT '',verify_hint TEXT DEFAULT '',source TEXT DEFAULT 'p4_core',sha12 TEXT NOT NULL);"
"CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(id UNINDEXED,title,category,tags,signal_pattern,body,example,"
"content='entries',content_rowid='rowid',tokenize='porter unicode61');"
"CREATE TRIGGER IF NOT EXISTS e_ai AFTER INSERT ON entries BEGIN INSERT INTO entries_fts(rowid,"+_F+") VALUES(new.rowid,new.id,new.title,new.category,new.tags,new.signal_pattern,new.body,new.example);END;"
"CREATE TRIGGER IF NOT EXISTS e_ad AFTER DELETE ON entries BEGIN INSERT INTO entries_fts(entries_fts,rowid,"+_F+") VALUES('delete',old.rowid,old.id,old.title,old.category,old.tags,old.signal_pattern,old.body,old.example);END;"
"CREATE TRIGGER IF NOT EXISTS e_au AFTER UPDATE ON entries BEGIN INSERT INTO entries_fts(entries_fts,rowid,"+_F+") VALUES('delete',old.rowid,old.id,old.title,old.category,old.tags,old.signal_pattern,old.body,old.example);"
"INSERT INTO entries_fts(rowid,"+_F+") VALUES(new.rowid,new.id,new.title,new.category,new.tags,new.signal_pattern,new.body,new.example);END;"
)

def skills_dir(root=None): return (Path(root) if root else Path.home()/"Gemini/harness")/"state/p4/skills"
def bank_path(bank, root=None):
    if not BANK_RE.match(bank): raise ValueError(bank)
    return skills_dir(root)/f"{bank}.sqlite"

def open_ro(p):
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row; c.execute("PRAGMA query_only=ON"); return c

def open_rw(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=5)
    c.row_factory = sqlite3.Row; c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=NORMAL"); return c

def _ro(bank, fn, default, root=None):
    p = bank_path(bank, root)
    if not p.exists(): return default
    c = open_ro(p)
    try: return fn(c)
    finally: c.close()

def ensure_bank(bank, domain="", description="", tags="", root=None):
    p = bank_path(bank, root); c = open_rw(p)
    try:
        c.executescript(DDL)
        for kv in (("bank_name",bank),("domain",domain or bank),("schema_version","1"),("description",description),("tags",tags)):
            c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE excluded.value!='' OR meta.value=''", kv)
        c.commit()
    finally: c.close()
    return p

def upsert_entries(bank, rows, root=None):
    c, ch = open_rw(ensure_bank(bank, root=root)), 0
    try:
        sql = "INSERT INTO entries VALUES("+",".join("?"*12)+") ON CONFLICT(id) DO UPDATE SET "+",".join(f"{k}=excluded.{k}" for k in _C[1:]+("sha12",))
        for raw in rows:
            rec = {k: str(raw.get(k, _D.get(k,""))).strip() for k in _C}
            sha = hashlib.sha256("\x1f".join(rec[k] for k in _C).encode()).hexdigest()[:12]
            cur = c.execute("SELECT sha12 FROM entries WHERE id=?", (rec["id"],)).fetchone()
            if cur and cur[0] == sha: continue
            c.execute(sql, [rec[k] for k in _C]+[sha]); ch += 1
        if ch: c.execute("INSERT INTO meta VALUES('updated_ts',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(int(time.time())),))
        c.commit()
    finally: c.close()
    return bank_stats(bank, root=root) | {"changed": ch}

def _fq(q): return " OR ".join(f'"{t}"' for t in re.findall(r"[A-Za-z0-9_]{2,}", q.lower())[:10])
def _sc(c, fq, lim): return [dict(r) for r in c.execute("SELECT e.*,ROUND(-bm25(entries_fts),4) score FROM entries_fts JOIN entries e ON e.rowid=entries_fts.rowid WHERE entries_fts MATCH ? ORDER BY bm25(entries_fts) LIMIT ?", (fq, int(lim)))]

def search_bank(bank, query, limit=5, root=None):
    fq = _fq(query)
    return _ro(bank, lambda c: _sc(c, fq, limit), [], root) if fq else []

def search_banks(query, banks=None, limit=5, root=None):
    sd, fq, hits = skills_dir(root), _fq(query), []
    if not fq: return []
    names = banks if banks is not None else (sorted(p.stem for p in sd.glob("*.sqlite") if BANK_RE.match(p.stem)) if sd.exists() else [])
    for b in names:
        hits.extend({"bank":b} | h for h in _ro(b, lambda c: _sc(c, fq, limit) if c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (_T,)).fetchone() else [], [], root))
    return sorted(hits, key=lambda r: float(r.get("score",0)), reverse=True)[:int(limit)]

def match_regex(bank, text, root=None):
    return _ro(bank, lambda c: [dict(r) for r in c.execute("SELECT id,title,category,severity,signal_pattern,verify_hint FROM entries WHERE signal_kind='regex' AND signal_pattern!=''") if re.search(r[4], text, re.M)], [], root)

def get_entry(bank, entry_id, root=None):
    return _ro(bank, lambda c: dict(r) if (r := c.execute("SELECT * FROM entries WHERE id=?", (entry_id,)).fetchone()) else None, None, root)

def bank_stats(bank, root=None):
    p = bank_path(bank, root)
    def _q(c):
        n = c.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        sh = [r[0] for r in c.execute("SELECT id||':'||sha12 FROM entries ORDER BY id")]
        cs = [r[0] for r in c.execute("SELECT DISTINCT category FROM entries ORDER BY category")]
        m = dict(c.execute("SELECT key,value FROM meta"))
        return {"bank":bank,"path":str(p),"bytes":p.stat().st_size,"rows":n,"categories":cs,"content_sha12":hashlib.sha256("\n".join(sh).encode()).hexdigest()[:12],"domain":m.get("domain",bank),"tags":m.get("tags","")}
    return _ro(bank, _q, {"bank":bank,"rows":0}, root)
