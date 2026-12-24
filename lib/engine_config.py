"""GemmaHarness v2 (p4) configuration & frozen-boundary guards."""
from __future__ import annotations
import hashlib, re, sys
from pathlib import Path
from typing import Any

VERSION = "2.0.0-alpha1"
ENGINE_ID = "gemma_sqlite_llm_v1"
SCHEMA_VERSION = 1

def repo_root(root: Path | None = None) -> Path:
    return Path(root).resolve() if root else (Path.home() / "Gemini" / "harness")

def p4_dir(root: Path | None = None) -> Path:
    d = repo_root(root) / "state" / "p4"
    d.mkdir(parents=True, exist_ok=True)
    return d

def brain_db_path(root: Path | None = None) -> Path:
    return p4_dir(root) / "brain.sqlite"

def thoughts_dir(root: Path | None = None) -> Path:
    d = p4_dir(root) / "thoughts"
    d.mkdir(parents=True, exist_ok=True)
    return d

def g1_marker_sha12(root: Path | None = None) -> str:
    gh = repo_root(root) / "bin" / "gharness.py"
    if not gh.is_file():
        return "MISSING"
    t = gh.read_text("utf-8", "replace")
    m = re.search(r"G1_GUARD_AND_EDITOR_BEGIN.*?G1_GUARD_AND_EDITOR_END", t, re.DOTALL)
    return hashlib.sha256((m.group(0) if m else t).encode()).hexdigest()[:12]

def guard_v1_and_g1(root: Path | None = None) -> dict[str, Any]:
    rp = repo_root(root)
    lib = str(rp / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    try:
        import core_seal as _s
        ok, bad, mf = _s.verify_v1_seal(rp)
    except Exception as e:
        return {"ok": False, "v1_ok": False, "v1_bad": [str(e)], "g1_ok": False, "g1_marker": "ERR"}
    cur_m = g1_marker_sha12(rp)
    exp_m = str(mf.get("g1_marker_sha12") or "")
    g1_ok = bool(cur_m != "MISSING" and (not exp_m or cur_m == exp_m))
    return {"ok": bool(ok and g1_ok), "v1_ok": bool(ok), "v1_bad": bad,
            "v1_files": int(mf.get("file_count") or 0), "v1_ver": mf.get("version"),
            "g1_ok": g1_ok, "g1_marker": cur_m, "g1_expected": exp_m}
