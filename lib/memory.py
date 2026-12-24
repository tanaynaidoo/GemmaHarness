import os
import ast
import json
import time
import sqlite3
from typing import Any, Dict, List, Optional

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.path.join(HARNESS_ROOT, "db", "harness_v1.sqlite")


def connect_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS working_memory (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        token_est INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );

    CREATE TABLE IF NOT EXISTS long_term_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        topic TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        tags TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'harness',
        updated_at REAL NOT NULL,
        UNIQUE(topic, title)
    );

    CREATE TABLE IF NOT EXISTS observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        summary TEXT NOT NULL,
        evidence TEXT NOT NULL DEFAULT '',
        confidence REAL NOT NULL DEFAULT 0.85,
        created_at REAL NOT NULL
    );

    CREATE TABLE IF NOT EXISTS code_symbols (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_path TEXT NOT NULL,
        symbol_type TEXT NOT NULL,
        symbol_name TEXT NOT NULL,
        line_start INTEGER NOT NULL,
        line_end INTEGER NOT NULL,
        signature TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL,
        UNIQUE(file_path, symbol_type, symbol_name, line_start)
    );

    CREATE TABLE IF NOT EXISTS local_patterns (
        pattern_key TEXT PRIMARY KEY,
        intent TEXT NOT NULL,
        template_out TEXT NOT NULL,
        hit_count INTEGER NOT NULL DEFAULT 1,
        tokens_saved_est INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL
    );

    CREATE TABLE IF NOT EXISTS token_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        route TEXT NOT NULL,
        raw_chars INTEGER NOT NULL,
        compact_chars INTEGER NOT NULL,
        ctx_tokens_est INTEGER NOT NULL,
        api_prompt_tokens INTEGER NOT NULL,
        api_out_tokens INTEGER NOT NULL,
        saved_tokens_est INTEGER NOT NULL,
        bloat_flag INTEGER NOT NULL DEFAULT 0,
        detail TEXT NOT NULL DEFAULT ''
    );

    CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
        topic, title, body, tags, content='long_term_notes', content_rowid='id'
    );

    CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON long_term_notes BEGIN
        INSERT INTO notes_fts(rowid, topic, title, body, tags)
        VALUES (new.id, new.topic, new.title, new.body, new.tags);
    END;

    CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON long_term_notes BEGIN
        INSERT INTO notes_fts(notes_fts, rowid, topic, title, body, tags)
        VALUES ('delete', old.id, old.topic, old.title, old.body, old.tags);
    END;

    CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON long_term_notes BEGIN
        INSERT INTO notes_fts(notes_fts, rowid, topic, title, body, tags)
        VALUES ('delete', old.id, old.topic, old.title, old.body, old.tags);
        INSERT INTO notes_fts(rowid, topic, title, body, tags)
        VALUES (new.id, new.topic, new.title, new.body, new.tags);
    END;
    """)
    conn.commit()


def upsert_note(
    conn: sqlite3.Connection,
    topic: str,
    title: str,
    body: str,
    tags: str = "",
    source: str = "harness",
) -> int:
    now = time.time()
    conn.execute(
        """
        INSERT INTO long_term_notes(topic, title, body, tags, source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic, title) DO UPDATE SET
            body=excluded.body,
            tags=excluded.tags,
            source=excluded.source,
            updated_at=excluded.updated_at
        """,
        (topic.strip(), title.strip(), body.strip(), tags.strip(), source, now),
    )
    row = conn.execute(
        "SELECT id FROM long_term_notes WHERE topic=? AND title=?",
        (topic.strip(), title.strip()),
    ).fetchone()
    conn.commit()
    return int(row["id"]) if row else -1


def add_observation(
    conn: sqlite3.Connection,
    category: str,
    summary: str,
    evidence: str = "",
    confidence: float = 0.85,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO observations(category, summary, evidence, confidence, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (category.strip(), summary.strip(), evidence.strip(), float(confidence), time.time()),
    )
    conn.commit()
    return int(cur.lastrowid)


def add_working_turn(conn: sqlite3.Connection, session_id: str, role: str, content: str) -> None:
    tok_est = max(1, (len(content) + 3) // 4) if content else 0
    conn.execute(
        "INSERT INTO working_memory(session_id, role, content, token_est, created_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, role, content, tok_est, time.time()),
    )
    conn.commit()


def prune_working_memory(conn: sqlite3.Connection, session_id: str, keep_last: int = 6) -> int:
    rows = conn.execute(
        "SELECT id FROM working_memory WHERE session_id=? ORDER BY id DESC",
        (session_id,),
    ).fetchall()
    if len(rows) <= keep_last:
        return 0
    old_ids = [r["id"] for r in rows[keep_last:]]
    placeholders = ",".join("?" for _ in old_ids)
    cur = conn.execute(f"DELETE FROM working_memory WHERE id IN ({placeholders})", old_ids)
    conn.commit()
    return int(cur.rowcount)


def search_notes(conn: sqlite3.Connection, query: str, limit: int = 4) -> List[Dict[str, Any]]:
    terms = [t.strip() for t in query.replace("?", " ").replace(",", " ").split() if len(t.strip()) >= 2]
    if not terms:
        return []
    fts_expr = " OR ".join(f'"{t.replace(chr(34), "")}"' for t in terms[:6])
    try:
        rows = conn.execute(
            """
            SELECT n.id, n.topic, n.title, n.body, n.tags, bm25(notes_fts) AS rank
            FROM notes_fts
            JOIN long_term_notes n ON n.id = notes_fts.rowid
            WHERE notes_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
            """,
            (fts_expr, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        like_pat = f"%{terms[0]}%"
        rows = conn.execute(
            """
            SELECT id, topic, title, body, tags, 0.0 AS rank
            FROM long_term_notes
            WHERE title LIKE ? OR body LIKE ? OR tags LIKE ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (like_pat, like_pat, like_pat, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def index_code_symbols(conn: sqlite3.Connection, roots: Optional[List[str]] = None) -> int:
    if roots is None:
        roots = [
            os.path.join(HARNESS_ROOT, "lib"),
            os.path.join(HARNESS_ROOT, "bin", "gharness.py"),
        ]
    indexed = 0
    now = time.time()
    for target in roots:
        files: List[str] = []
        if os.path.isfile(target) and target.endswith(".py"):
            files.append(target)
        elif os.path.isdir(target):
            for r, _, fns in os.walk(target):
                for fn in sorted(fns):
                    if fn.endswith(".py"):
                        files.append(os.path.join(r, fn))
        for fp in files:
            try:
                src = open(fp, "r", encoding="utf-8", errors="replace").read()
                tree = ast.parse(src, filename=fp)
            except Exception:
                continue
            rel = os.path.relpath(fp, HARNESS_ROOT)
            conn.execute("DELETE FROM code_symbols WHERE file_path=?", (rel,))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    stype = "class" if isinstance(node, ast.ClassDef) else "func"
                    lineno = getattr(node, "lineno", 1)
                    end_lineno = getattr(node, "end_lineno", lineno)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        args = [a.arg for a in node.args.args]
                        sig = f"def {node.name}({', '.join(args[:6])})"
                    else:
                        sig = f"class {node.name}"
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO code_symbols
                        (file_path, symbol_type, symbol_name, line_start, line_end, signature, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (rel, stype, node.name, lineno, end_lineno, sig, now),
                    )
                    indexed += 1
    conn.commit()
    return indexed


def find_symbols(conn: sqlite3.Connection, name_query: str, limit: int = 8) -> List[Dict[str, Any]]:
    q = f"%{name_query.strip()}%"
    rows = conn.execute(
        """
        SELECT file_path, symbol_type, symbol_name, line_start, line_end, signature
        FROM code_symbols
        WHERE symbol_name LIKE ? OR signature LIKE ? OR file_path LIKE ?
        ORDER BY file_path, line_start
        LIMIT ?
        """,
        (q, q, q, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def record_pattern(conn: sqlite3.Connection, key: str, intent: str, template_out: str, saved_est: int = 400) -> None:
    now = time.time()
    conn.execute(
        """
        INSERT INTO local_patterns(pattern_key, intent, template_out, hit_count, tokens_saved_est, updated_at)
        VALUES (?, ?, ?, 1, ?, ?)
        ON CONFLICT(pattern_key) DO UPDATE SET
            template_out=excluded.template_out,
            hit_count=local_patterns.hit_count + 1,
            tokens_saved_est=local_patterns.tokens_saved_est + excluded.tokens_saved_est,
            updated_at=excluded.updated_at
        """,
        (key, intent, template_out, int(saved_est), now),
    )
    conn.commit()


def lookup_pattern(conn: sqlite3.Connection, key: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT pattern_key, intent, template_out, hit_count, tokens_saved_est FROM local_patterns WHERE pattern_key=?",
        (key,),
    ).fetchone()
    if not row:
        return None
    conn.execute(
        "UPDATE local_patterns SET hit_count = hit_count + 1, updated_at = ? WHERE pattern_key=?",
        (time.time(), key),
    )
    conn.commit()
    return dict(row)

def prune_all_working_memory(conn: sqlite3.Connection, keep_last_per_session: int = 4) -> int:
    sessions = conn.execute("SELECT DISTINCT session_id FROM working_memory").fetchall()
    removed = 0
    for srow in sessions:
        sid = srow["session_id"]
        removed += prune_working_memory(conn, sid, keep_last=keep_last_per_session)
    conn.commit()
    return removed


def checkpoint_wal(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA wal_checkpoint(PASSIVE);").fetchone()
    return str(tuple(row)) if row else "(0, 0, 0)"

def list_recent_notes(conn: sqlite3.Connection, limit: int = 5) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, topic, title, body, tags, updated_at FROM long_term_notes ORDER BY id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [dict(r) for r in rows]


def list_recent_observations(conn: sqlite3.Connection, limit: int = 5) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, category, summary, evidence, confidence, created_at FROM observations ORDER BY id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [dict(r) for r in rows]


def prune_duplicate_turn_notes(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        "SELECT id, body FROM long_term_notes WHERE source = 'think_facilitate' ORDER BY id ASC"
    ).fetchall()
    seen_q = set()
    removed = 0
    for r in rows:
        body = str(r["body"] or "")
        q_part = body.split(" | ctx=", 1)[0].split(" -> A:", 1)[0].strip().lower()
        if not q_part:
            continue
        if q_part in seen_q:
            conn.execute("DELETE FROM long_term_notes WHERE id = ?", (r["id"],))
            removed += 1
        else:
            seen_q.add(q_part)
    if removed:
        conn.commit()
    return removed
