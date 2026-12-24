"""Cycle System v1 Freeze Seal Verifier (read-only integrity guard for Cycle v2 dev)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

MANIFEST_REL = "config/core_manifest.json"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_v1_seal(root: Path | None = None) -> tuple[bool, list[str], dict[str, Any]]:
    rp = Path(root).resolve() if root else Path.home() / "Gemini" / "harness"
    mp = rp / MANIFEST_REL
    if not mp.is_file():
        return False, ["missing config/core_manifest.json"], {}
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    files = dict(manifest.get("files") or {})
    bad: list[str] = []
    for rel, exp in sorted(files.items()):
        fp = rp / rel
        if not fp.is_file():
            bad.append(f"MISSING:{rel}")
        elif sha256_file(fp) != exp:
            bad.append(f"MODIFIED:{rel}")
    return len(bad) == 0, bad, manifest
