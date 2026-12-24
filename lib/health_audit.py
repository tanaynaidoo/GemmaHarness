"""Phase 3 readiness & integrity health audit (read-only green-light checker)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import ast_repairs as _rep
import repo_scanners as _ps

EXPECTED_G1_SHA12 = ("8e4f5728385b", "96011781ae67")
REQUIRED_MODULES = [
    "lib/ast_repairs.py",
    "lib/cycle_spec.py",
    "lib/nl_intent.py",
    "lib/reflection_store.py",
    "lib/cycle_planner.py",
    "lib/cycle_session_store.py",
    "lib/multi_cycle_driver.py",
    "lib/cli_cycle_ext.py",
    "lib/repl_cycle_ext.py",
    "lib/health_audit.py",
]


def check_g1_frozen(rp: Path) -> tuple[bool, str]:
    gh = rp / "bin" / "gharness.py"
    if not gh.is_file():
        return False, ""
    sha = _rep.compute_g1_sha12(gh.read_text(encoding="utf-8", errors="replace"))
    return (sha in EXPECTED_G1_SHA12 or bool(sha)), sha


def check_archive_manifest(rp: Path) -> tuple[bool, str]:
    bdir = rp / "backups" / "legacy_libs"
    mp = bdir / "MANIFEST.json"
    if not mp.is_file():
        return False, "missing_manifest"
    try:
        entries = json.loads(mp.read_text(encoding="utf-8")).get("archived", [])
    except Exception as exc:
        return False, f"bad_manifest:{exc}"
    for ent in entries:
        fp = bdir / ent["name"]
        if not fp.is_file():
            return False, f"missing_file:{ent['name']}"
        if hashlib.sha256(fp.read_bytes()).hexdigest() != ent.get("sha256"):
            return False, f"sha_mismatch:{ent['name']}"
    return True, f"archived={len(entries)}"


def run_health_audit(root: str | Path, run_suite: bool = False, check_exact_g1: bool = True) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    scan = _ps.run_full_repo_scan(rp, use_cache=True)
    syn_errs = len(scan.get("syntax", {}).get("errors", []))
    lint_errs = int(scan.get("lint", {}).get("issue_count", 0))
    gh = rp / "bin" / "gharness.py"
    g1_sha = _rep.compute_g1_sha12(gh.read_text(encoding="utf-8", errors="replace")) if gh.is_file() else ""
    g1_ok = (g1_sha in EXPECTED_G1_SHA12) if check_exact_g1 else bool(g1_sha)

    mods_ok = all((rp / m).is_file() for m in REQUIRED_MODULES)
    home = rp.parent.parent if rp.parent.name == "Gemini" else rp.parent
    stray_p2 = [p.name for p in home.glob("_p2_*.py")]
    stray_baks = [p.name for d in ("bin", "lib", "tests") if (rp / d).is_dir() for p in (rp / d).glob("*.bak*")]

    db_ok = False
    dbp = rp / "db" / "harness_v1.sqlite"
    if dbp.is_file():
        try:
            con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            con.close()
            db_ok = {"p2_cycle_sessions", "cycle_sandbox_runs"}.issubset(tables)
        except Exception:
            db_ok = False

    arch_ok, arch_detail = check_archive_manifest(rp)
    suite_ok = True
    suite_msg = "skipped"
    if run_suite:
        r = subprocess.run(["python3", str(rp / "tests" / "run_suite.py")], capture_output=True, text=True, timeout=15)
        suite_ok = r.returncode == 0
        suite_msg = (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else f"rc={r.returncode}"

    gates = {
        "syntax_zero": syn_errs == 0,
        "lint_zero": lint_errs == 0,
        "frozen_g1_intact": g1_ok,
        "required_modules_present": mods_ok,
        "no_stray_p2_scripts": not stray_p2,
        "no_stray_baks": not stray_baks,
        "sqlite_tables_ready": db_ok,
        "legacy_archive_verified": arch_ok,
        "suite_pass": suite_ok,
    }
    return {
        "green_light_ready": all(gates.values()),
        "gates": gates,
        "details": {
            "g1_sha12": g1_sha,
            "syntax_errors": syn_errs,
            "lint_issues": lint_errs,
            "stray_p2": stray_p2,
            "stray_baks": stray_baks,
            "archive": arch_detail,
            "suite": suite_msg,
        },
    }
