"""AST import-aware test coverage map (replaces naive test_<stem>.py guessing)."""
from __future__ import annotations
import ast
from pathlib import Path
from typing import Any
import brain_db as db, engine_config as cfg

def _imports_in_file(fp: Path) -> set[str]:
    mods: set[str] = set()
    try:
        tree = ast.parse(fp.read_text("utf-8", "replace"))
    except Exception:
        return mods
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                mods.add(a.name.split(".")[0])
                mods.add(a.name.split(".")[-1])
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
            mods.add(n.module.split(".")[-1])
        elif isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            fn = n.func
            if (isinstance(fn, ast.Attribute) and fn.attr == "import_module") or (isinstance(fn, ast.Name) and fn.id == "import_module"):
                nm = n.args[0].value.strip()
                if nm:
                    mods.add(nm.split(".")[0])
                    mods.add(nm.split(".")[-1])
    return mods

def build_coverage_map(root: Path | None = None) -> dict[str, list[str]]:
    rp = cfg.repo_root(root)
    tdir = rp / "tests"
    ldir = rp / "lib"
    lib_stems = {f.stem for f in ldir.glob("*.py")} if ldir.is_dir() else set()
    cov: dict[str, list[str]] = {}
    if not tdir.is_dir():
        return cov
    for tf in sorted(tdir.glob("test_*.py")):
        rel_t = f"tests/{tf.name}"
        for m in sorted(_imports_in_file(tf)):
            if m in lib_stems:
                cov.setdefault(f"lib/{m}.py", []).append(rel_t)
    return {k: sorted(set(v)) for k, v in sorted(cov.items())}

def reconcile_untested_gaps(root: Path | None = None, apply: bool = False) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    cov = build_coverage_map(rp)
    if not cfg.brain_db_path(rp).is_file():
        return {"ok": False, "reason": "missing_db", "false_positives": [], "applied": 0}
    with db.connect(rp) as c:
        ex = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "capability_gaps" not in ex:
            return {"ok": False, "reason": "missing_table", "false_positives": [], "applied": 0}
        rows = c.execute("SELECT gap_key FROM capability_gaps WHERE status='proposed' AND gap_key LIKE 'untested:lib/%'").fetchall()
    fps = []
    for r in rows:
        gk = str(r[0]); rel = gk.split(":", 1)[1].strip()
        if rel in cov:
            fps.append({"gap_key": gk, "target": rel, "covered_by": cov[rel]})
    applied = 0
    if apply and fps:
        now = db.utc_now()
        with db.connect(rp) as c:
            for item in fps:
                c.execute("UPDATE capability_gaps SET status='covered_by_import', updated_at=? WHERE gap_key=?", (now, item["gap_key"]))
                applied += 1
    return {"ok": True, "covered_modules": len(cov), "false_positives": fps, "applied": applied, "dry_run": not apply}
