import hashlib
import json
import os
import time
from typing import Any, Dict, Optional

CACHE_DIR = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'cache')
USAGE_LOG = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'logs', 'usage.jsonl')


def cache_key(namespace: str, payload: str) -> str:
    h = hashlib.sha256(f"{namespace}:{payload}".encode("utf-8")).hexdigest()[:16]
    return os.path.join(CACHE_DIR, f"{namespace}_{h}.json")


def get_cached(namespace: str, payload: str, ttl_seconds: int = 3600) -> Optional[Any]:
    p = cache_key(namespace, payload)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if time.time() - obj.get("ts", 0) <= ttl_seconds:
            return obj.get("value")
    except Exception:
        return None
    return None


def set_cached(namespace: str, payload: str, value: Any) -> None:
    os.makedirs(CACHE_DIR, exist_ok=True)
    p = cache_key(namespace, payload)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "value": value}, f, separators=(",", ":"))
    os.replace(tmp, p)


def record_usage(mode: str, model: str, prompt_chars: int, out_chars: int, usage: Optional[Dict[str, Any]] = None) -> None:
    os.makedirs(os.path.dirname(USAGE_LOG), exist_ok=True)
    rec = {
        "ts": int(time.time()),
        "mode": mode,
        "model": model,
        "prompt_chars": prompt_chars,
        "out_chars": out_chars,
        "usage": usage or {},
    }
    with open(USAGE_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")
