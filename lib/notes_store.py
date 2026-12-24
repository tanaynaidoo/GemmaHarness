import hashlib
import json
import os
import re
import time
from typing import Dict, List, Optional

NOTES_ROOT = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'notes')
TOPICS_DIR = os.path.join(NOTES_ROOT, "topics")
INDEX_PATH = os.path.join(NOTES_ROOT, "INDEX.json")


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    return s[:48] or "note"


def ensure_store() -> Dict:
    os.makedirs(TOPICS_DIR, exist_ok=True)
    if not os.path.isfile(INDEX_PATH):
        idx = {"version": 1, "notes_dir": NOTES_ROOT, "entries": []}
        save_index(idx)
        return idx
    with open(INDEX_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_index(idx: Dict) -> None:
    os.makedirs(NOTES_ROOT, exist_ok=True)
    tmp = INDEX_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(idx, f, indent=2, sort_keys=True)
    os.replace(tmp, INDEX_PATH)


def write_note(key: str, title: str, body: str, tags: Optional[List[str]] = None) -> Dict:
    idx = ensure_store()
    safe_key = _slug(key)
    rel_file = os.path.join("topics", f"{safe_key}.md")
    full_path = os.path.join(NOTES_ROOT, rel_file)
    content = f"# {title}\n\n{body.strip()}\n"
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(content)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
    entry = {
        "key": safe_key,
        "title": title,
        "path": rel_file,
        "tags": sorted(set(tags or [])),
        "chars": len(content),
        "sha12": digest,
        "updated_at": int(time.time()),
    }
    entries = [e for e in idx.get("entries", []) if e.get("key") != safe_key]
    entries.append(entry)
    entries.sort(key=lambda x: x["key"])
    idx["entries"] = entries
    save_index(idx)
    return entry


def read_note(key: str) -> Optional[str]:
    idx = ensure_store()
    safe_key = _slug(key)
    for e in idx.get("entries", []):
        if e.get("key") == safe_key:
            full_path = os.path.join(NOTES_ROOT, e["path"])
            if os.path.isfile(full_path):
                with open(full_path, "r", encoding="utf-8") as f:
                    return f.read()
    return None


def find_notes(query: str) -> List[Dict]:
    idx = ensure_store()
    q = query.lower().strip()
    if not q:
        return idx.get("entries", [])
    matches = []
    for e in idx.get("entries", []):
        hay = " ".join([
            e.get("key", ""),
            e.get("title", ""),
            " ".join(e.get("tags", [])),
        ]).lower()
        if q in hay:
            matches.append(e)
    return matches


def compact_index_summary() -> str:
    idx = ensure_store()
    compact = [
        {"k": e["key"], "p": e["path"], "t": e.get("tags", []), "n": e["chars"]}
        for e in idx.get("entries", [])
    ]
    return json.dumps({"dir": NOTES_ROOT, "notes": compact}, separators=(",", ":"))
