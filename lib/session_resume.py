import os
import json
import time
from typing import Any, Dict, List, Optional

import memory as m1

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACTIVE_SESSION_JSON = os.path.join(HARNESS_ROOT, "config", "active_session.json")


def ensure_checkpoint_schema(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS session_checkpoints (
            session_id TEXT PRIMARY KEY,
            topic TEXT NOT NULL DEFAULT 'general',
            rolling_summary TEXT NOT NULL,
            turn_count INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.commit()


def save_exit_checkpoint(
    session_id: str,
    topic: str = "general",
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    rows = conn.execute(
        "SELECT role, content FROM working_memory WHERE session_id = ? ORDER BY id DESC LIMIT 4",
        (session_id,),
    ).fetchall()
    ordered = list(reversed(rows))
    snippets = [f"{r['role']}: {str(r['content'])[:90]}" for r in ordered]
    rolling = " | ".join(snippets) if snippets else "New session initialized."
    now = time.time()
    conn.execute(
        """
        INSERT INTO session_checkpoints(session_id, topic, rolling_summary, turn_count, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            topic=excluded.topic,
            rolling_summary=excluded.rolling_summary,
            turn_count=excluded.turn_count,
            updated_at=excluded.updated_at
        """,
        (session_id, topic, rolling, len(ordered), now),
    )
    conn.commit()
    conn.close()

    os.makedirs(os.path.dirname(ACTIVE_SESSION_JSON), exist_ok=True)
    state = {
        "active_session_id": session_id,
        "topic": topic,
        "saved_at": now,
        "turn_count": len(ordered),
    }
    with open(ACTIVE_SESSION_JSON, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    return {"session_id": session_id, "topic": topic, "turn_count": len(ordered), "rolling_summary": rolling}


def resume_last_session(db_path: str = m1.DB_PATH) -> Dict[str, Any]:
    sid = "v1_default"
    if os.path.isfile(ACTIVE_SESSION_JSON):
        try:
            data = json.load(open(ACTIVE_SESSION_JSON, "r", encoding="utf-8"))
            sid = str(data.get("active_session_id") or sid)
        except Exception:
            pass

    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    cp = conn.execute(
        "SELECT session_id, topic, rolling_summary, turn_count, updated_at FROM session_checkpoints WHERE session_id = ?",
        (sid,),
    ).fetchone()
    turns = conn.execute(
        "SELECT role, content, created_at FROM working_memory WHERE session_id = ? ORDER BY id ASC",
        (sid,),
    ).fetchall()
    conn.close()
    return {
        "resumed": cp is not None or len(turns) > 0,
        "session_id": sid,
        "checkpoint": dict(cp) if cp else None,
        "turns": [dict(r) for r in turns],
        "api_tokens_used": 0,
    }


def update_session_topic(
    session_id: str,
    new_topic: str,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    clean_topic = (new_topic or "general").strip() or "general"
    return save_exit_checkpoint(session_id=session_id, topic=clean_topic, db_path=db_path)


def list_session_checkpoints(
    limit: int = 10,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    rows = conn.execute(
        "SELECT session_id, topic, rolling_summary, turn_count, updated_at "
        "FROM session_checkpoints ORDER BY updated_at DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    conn.close()
    return {
        "checkpoints": [dict(r) for r in rows],
        "api_tokens_used": 0,
    }


def recall_checkpoint_notes(
    session_id: str,
    limit: int = 3,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    cp = conn.execute(
        "SELECT session_id, topic, rolling_summary FROM session_checkpoints WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    topic = str(cp["topic"]) if cp else "general"
    query_terms = topic.replace("_", " ")
    notes = m1.search_notes(conn, query_terms, limit=int(limit))
    conn.close()
    return {
        "session_id": session_id,
        "topic": topic,
        "notes": notes,
        "api_tokens_used": 0,
    }


def build_resume_brief(
    max_chars: int = 220,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    state = resume_last_session(db_path=db_path)
    sid = state["session_id"]
    cp = state.get("checkpoint") or {}
    topic = str(cp.get("topic") or "general")
    rec = recall_checkpoint_notes(sid, limit=1, db_path=db_path)
    top_note = (rec.get("notes") or [{}])[0]
    note_hint = str(top_note.get("title") or "")
    turns = state.get("turns") or []
    tail = " | ".join(f"{t['role']}:{str(t['content'])[:60]}" for t in turns[-2:])
    brief = f"session={sid} topic={topic}"
    if note_hint:
        brief += f" note={note_hint}"
    if tail:
        brief += f" | {tail}"
    brief = brief[: int(max_chars)]
    return {
        "resumed": state["resumed"],
        "session_id": sid,
        "topic": topic,
        "brief": brief,
        "api_tokens_used": 0,
    }


def run_sandbox_session_turn(
    prompt_text: str,
    session_id: str = "sbx_chat_v1",
    topic: str = "sandbox_multiturn",
    allow_live_api: bool = True,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    import think_token as tv
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    prior_rows = conn.execute(
        "SELECT role, content FROM working_memory WHERE session_id = ? ORDER BY id DESC LIMIT 4",
        (session_id,),
    ).fetchall()
    conn.close()
    prior_list = [dict(r) for r in reversed(prior_rows)]
    res = tv.run_thinking_turn(
        prompt_text,
        session_id=session_id,
        allow_live_api=allow_live_api,
        db_path=db_path,
    )
    cp = save_exit_checkpoint(session_id=session_id, topic=topic, db_path=db_path)
    return {
        "session_id": session_id,
        "prior_turns_seen": len(prior_list),
        "prior_turns": prior_list,
        "route": res.get("route"),
        "reply": res.get("reply"),
        "telemetry": res.get("telemetry"),
        "trace": res.get("trace"),
        "checkpoint": cp,
    }


def prune_old_checkpoints(
    keep_last: int = 6,
    db_path: str = m1.DB_PATH,
) -> int:
    active_sid = None
    if os.path.isfile(ACTIVE_SESSION_JSON):
        try:
            active_sid = json.load(open(ACTIVE_SESSION_JSON, "r", encoding="utf-8")).get("active_session_id")
        except Exception:
            active_sid = None
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    rows = conn.execute(
        "SELECT session_id FROM session_checkpoints ORDER BY updated_at DESC"
    ).fetchall()
    sids = [str(r["session_id"]) for r in rows]
    keep_set = set(sids[: max(1, int(keep_last))])
    if active_sid:
        keep_set.add(str(active_sid))
    removed = 0
    for sid in sids:
        if sid not in keep_set:
            conn.execute("DELETE FROM session_checkpoints WHERE session_id = ?", (sid,))
            removed += 1
    if removed:
        conn.commit()
    conn.close()
    return removed


def resume_session_by_id(
    session_id: str,
    set_active: bool = True,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    sid = (session_id or "v1_default").strip() or "v1_default"
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    cp = conn.execute(
        "SELECT session_id, topic, rolling_summary, turn_count, updated_at FROM session_checkpoints WHERE session_id = ?",
        (sid,),
    ).fetchone()
    turns = conn.execute(
        "SELECT role, content, created_at FROM working_memory WHERE session_id = ? ORDER BY id ASC",
        (sid,),
    ).fetchall()
    conn.close()
    found = cp is not None or len(turns) > 0
    if found and set_active:
        os.makedirs(os.path.dirname(ACTIVE_SESSION_JSON), exist_ok=True)
        with open(ACTIVE_SESSION_JSON, "w", encoding="utf-8") as f:
            json.dump({
                "active_session_id": sid,
                "topic": str(cp["topic"]) if cp else "general",
                "saved_at": time.time(),
                "turn_count": len(turns),
            }, f, indent=2)
    return {
        "resumed": found,
        "session_id": sid,
        "checkpoint": dict(cp) if cp else None,
        "turns": [dict(r) for r in turns],
        "api_tokens_used": 0,
    }


def format_session_digest(
    session_id: str,
    db_path: str = m1.DB_PATH,
) -> str:
    state = resume_session_by_id(session_id, set_active=False, db_path=db_path)
    cp = state.get("checkpoint") or {}
    topic = str(cp.get("topic") or "general")
    turns = state.get("turns") or []
    last_u = next((str(t["content"])[:70] for t in reversed(turns) if t.get("role") == "user"), "none")
    last_a = next((str(t["content"])[:85] for t in reversed(turns) if t.get("role") == "assistant"), "none")
    return (
        f"[Session {state['session_id']} | topic={topic} | turns={len(turns)} | 0 API tokens]\n"
        f"  Last User : {last_u}\n"
        f"  Last Reply: {last_a}"
    )


def list_recent_checkpoints(
    limit: int = 8,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    ensure_checkpoint_schema(conn)
    rows = conn.execute(
        "SELECT session_id, topic, turn_count, updated_at FROM session_checkpoints ORDER BY updated_at DESC LIMIT ?",
        (max(1, int(limit)),),
    ).fetchall()
    conn.close()
    items = [dict(r) for r in rows]
    return {"checkpoints": items, "count": len(items), "api_tokens_used": 0}


def format_session_transcript(
    session_id: str,
    max_turns: int = 6,
    db_path: str = m1.DB_PATH,
) -> str:
    state = resume_session_by_id(session_id, set_active=False, db_path=db_path)
    turns = (state.get("turns") or [])[-max(1, int(max_turns)):]
    if not turns:
        return f"[Transcript {state['session_id']} | empty | 0 API tokens]"
    lines = [f"[Transcript {state['session_id']} | showing={len(turns)} | 0 API tokens]"]
    for idx, t in enumerate(turns, start=1):
        role = str(t.get("role") or "unknown")
        body = str(t.get("content") or "").strip().replace("\n", " ")[:120]
        lines.append(f"  {idx}. {role}: {body}")
    return "\n".join(lines)
