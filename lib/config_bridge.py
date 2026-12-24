import os
import json
import time
from typing import Any, Dict, List

import memory as m1

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SETTINGS_PATH = os.path.join(HARNESS_ROOT, "config", "v1_settings.json")
NOTES_EXPORT_PATH = os.path.join(HARNESS_ROOT, "config", "notes_editable.json")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "version": "1.0.0-alpha",
    "thinking_trace": True,
    "thinking_pace_ms": 0,
    "adaptive_bloat_guard": True,
    "max_context_tokens_on_short_prompt": 24,
    "max_long_ctx_tokens": 48,
    "facilitation_style": "concise",
    "short_prompt_char_threshold": 45,
    "hydrate_terse_outputs": True,
    "default_route_preference": "local_first",
}


def load_settings(path: str = SETTINGS_PATH) -> Dict[str, Any]:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.isfile(path):
        save_settings(DEFAULT_SETTINGS, path)
        return dict(DEFAULT_SETTINGS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = dict(DEFAULT_SETTINGS)
        if isinstance(data, dict):
            merged.update(data)
        return merged
    except Exception:
        return dict(DEFAULT_SETTINGS)


def save_settings(cfg: Dict[str, Any], path: str = SETTINGS_PATH) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, sort_keys=True)
        f.write("\n")
    return path


def export_notes_to_json(db_path: str = m1.DB_PATH, out_path: str = NOTES_EXPORT_PATH) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    rows = conn.execute(
        "SELECT id, topic, title, body, tags, source, updated_at FROM long_term_notes ORDER BY id ASC"
    ).fetchall()
    conn.close()
    payload = {
        "exported_at": time.time(),
        "count": len(rows),
        "notes": [dict(r) for r in rows],
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")
    return {"out_path": out_path, "count": len(rows), "api_calls": 0}


def import_notes_from_json(in_path: str = NOTES_EXPORT_PATH, db_path: str = m1.DB_PATH) -> Dict[str, Any]:
    if not os.path.isfile(in_path):
        return {"imported": 0, "api_calls": 0, "error": "file_not_found"}
    with open(in_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    notes: List[Dict[str, Any]] = data.get("notes", []) if isinstance(data, dict) else []
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    imported = 0
    for n in notes:
        topic = str(n.get("topic", "general")).strip()
        title = str(n.get("title", "")).strip()
        body = str(n.get("body", "")).strip()
        tags = str(n.get("tags", "")).strip()
        if title and body:
            m1.upsert_note(conn, topic, title, body, tags=tags, source="json_bridge")
            imported += 1
    conn.close()
    return {"imported": imported, "api_calls": 0}
