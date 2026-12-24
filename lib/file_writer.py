import os
import re
import time
from typing import Dict

SANDBOX_ROOT = os.path.realpath(os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'sandbox'))
FILE_WRITE_RE = re.compile(r"\[\[FILE:WRITE:([^|\]]+)\|([^\]]*)\]\]")


def write_sandbox_file(rel_or_name: str, content: str) -> Dict:
    os.makedirs(SANDBOX_ROOT, exist_ok=True)
    cleaned_rel = rel_or_name.strip().lstrip("/")
    if cleaned_rel.startswith("sandbox/"):
        cleaned_rel = cleaned_rel[len("sandbox/"):]
    target = os.path.realpath(os.path.join(SANDBOX_ROOT, cleaned_rel))
    if not (target == SANDBOX_ROOT or target.startswith(SANDBOX_ROOT + os.sep)):
        raise ValueError(f"Path escapes sandbox: {rel_or_name}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(content)
    return {
        "ok": True,
        "path": target,
        "bytes": os.path.getsize(target),
        "updated_at": int(time.time()),
    }
