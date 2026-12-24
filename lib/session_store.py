import json
import os
import time
from typing import Any, Dict, List

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INSTANCES_ROOT = os.path.join(HARNESS_ROOT, "instances")
SESSIONS_DIR = os.path.join(HARNESS_ROOT, "sandbox", "chats")
SETTINGS_FILE = os.path.join(HARNESS_ROOT, "sandbox", "settings.json")
USAGE_LOG = os.path.join(HARNESS_ROOT, "logs", "usage.jsonl")

DEFAULT_INSTRUCTIONS_DIR = os.path.join(HARNESS_ROOT, "instructions", "general")
DEFAULT_NOTES_DIR = os.path.join(HARNESS_ROOT, "notes", "instance1")
DEFAULT_HOME_DIR = os.path.join(HARNESS_ROOT, "sandbox")


def ensure_instance_dir(instance_name: str = "instance1") -> str:
    safe = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (instance_name or "instance1"))
    idir = os.path.join(INSTANCES_ROOT, safe)
    os.makedirs(os.path.join(idir, "notes"), exist_ok=True)
    os.makedirs(os.path.join(idir, "chats"), exist_ok=True)
    os.makedirs(os.path.join(idir, "observations"), exist_ok=True)
    return idir


def next_instance_name() -> str:
    os.makedirs(INSTANCES_ROOT, exist_ok=True)
    existing = [d for d in os.listdir(INSTANCES_ROOT) if os.path.isdir(os.path.join(INSTANCES_ROOT, d))]
    idx = len(existing) + 1
    while f"instance{idx}" in existing:
        idx += 1
    return f"instance{idx}"


def record_instance_observation(instance_name: str, user_q: str, reply: str) -> str:
    idir = ensure_instance_dir(instance_name)
    obs_path = os.path.join(idir, "observations", "observations.jsonl")
    entry = {
        "ts": int(time.time()),
        "instance": instance_name,
        "q": (user_q or "")[:300],
        "a": (reply or "")[:500],
    }
    with open(obs_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, separators=(",", ":")) + "\n")
    return obs_path


def load_settings() -> Dict[str, Any]:
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    inst_dir = ensure_instance_dir("instance1")
    defaults = {
        "active_instance": "instance1",
        "instance_dir": inst_dir,
        "instructions_dir": DEFAULT_INSTRUCTIONS_DIR,
        "notes_dir": DEFAULT_NOTES_DIR,
        "home_dir": DEFAULT_HOME_DIR,
        "cwd": os.path.expanduser("~"),
    }
    if os.path.isfile(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k, v in defaults.items():
                        data.setdefault(k, v)
                    return data
        except Exception:
            pass
    return defaults


def save_settings(cfg: Dict[str, Any]) -> Dict[str, Any]:
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return cfg


def save_chat_session(messages: List[Dict[str, str]], summary: str = "", label: str = "", instance_name: str = "instance1") -> str:
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    idir = ensure_instance_dir(instance_name)
    ts = int(time.time())
    safe_lbl = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (label or f"{instance_name}_{ts}"))[:32]
    fname = f"{ts}_{safe_lbl}.json"
    payload = {
        "saved_at": ts,
        "instance": instance_name,
        "label": safe_lbl,
        "summary": summary,
        "messages": messages,
    }
    fpath = os.path.join(SESSIONS_DIR, fname)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    with open(os.path.join(idir, "chats", fname), "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return fpath


def list_saved_chats() -> List[Dict[str, Any]]:
    if not os.path.isdir(SESSIONS_DIR):
        return []
    items = []
    for fn in sorted(os.listdir(SESSIONS_DIR), reverse=True):
        if not fn.endswith(".json"):
            continue
        fp = os.path.join(SESSIONS_DIR, fn)
        try:
            with open(fp, "r", encoding="utf-8") as f:
                d = json.load(f)
            items.append({
                "file": fn,
                "path": fp,
                "instance": d.get("instance", "instance1"),
                "label": d.get("label", fn),
                "turns": len(d.get("messages", [])),
                "has_summary": bool(d.get("summary")),
            })
        except Exception:
            items.append({"file": fn, "path": fp, "instance": "instance1", "label": fn, "turns": 0, "has_summary": False})
    return items


def load_chat_session(path_or_name: str) -> Dict[str, Any]:
    cand = path_or_name
    if not os.path.isabs(cand):
        cand = os.path.join(SESSIONS_DIR, path_or_name)
    with open(cand, "r", encoding="utf-8") as f:
        return json.load(f)


def build_local_summary(messages: List[Dict[str, str]], prev_summary: str = "") -> str:
    parts: List[str] = []
    if prev_summary.strip():
        parts.append(f"Prior: {prev_summary.strip()[:220]}")
    turn_idx = 1
    i = 0
    while i < len(messages):
        m = messages[i]
        role = m.get("role", "user")
        txt = " ".join((m.get("text") or "").split())
        if role == "user":
            if txt:
                parts.append(f"U{turn_idx}: {txt[:100]}")
            if i + 1 < len(messages) and messages[i + 1].get("role") == "assistant":
                atxt = " ".join((messages[i + 1].get("text") or "").split())
                if atxt:
                    parts.append(f"A{turn_idx}: {atxt[:100]}")
                i += 2
            else:
                i += 1
            turn_idx += 1
        else:
            if txt:
                parts.append(f"A{turn_idx}: {txt[:100]}")
            i += 1
    return (" | ".join(parts))[:800]


def tail_file(path: str, max_lines: int = 15) -> List[str]:
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    return lines[-max_lines:]
