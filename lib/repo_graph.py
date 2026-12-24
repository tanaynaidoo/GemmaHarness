"""GemmaHarness v2 AST repo indexer v1.2 with fan-in impact-weighted gap scoring."""
from __future__ import annotations
import ast, json
from pathlib import Path
from typing import Any
import brain_db as db
import engine_config as cfg

def _v1_sealed_set(rp: Path) -> set[str]:
    mp = rp / "config" / "core_manifest.json"
    if not mp.is_file(): return set()
    try: return set((json.loads(mp.read_text("utf-8")).get("files") or {}).keys())
    except Exception: return set()

def scan_and_index(root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); db.init_db(rp); now = db.utc_now(); v1_set = _v1_sealed_set(rp)
    files_info, sym_rows, all_imports, syn_errs = [], [], {}, []
    py_files = [fp for sub in ("bin", "lib", "tests") if (rp / sub).is_dir() for fp in sorted((rp / sub).glob("*.py"))]
    for fp in py_files:
        rel = fp.relative_to(rp).as_posix()
        txt = fp.read_text("utf-8", "replace")
        n_lines = len(txt.splitlines())
        is_test = int(rel.startswith("tests/") or Path(rel).name.startswith("test_"))
        is_frozen = int(rel in v1_set or ("G1_GUARD_AND_EDITOR_BEGIN" in txt))
        imports, has_doc, syn_ok = set(), 0, 1
        try:
            tree = ast.parse(txt, filename=rel)
            has_doc = int(bool(ast.get_docstring(tree)))
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    sym_rows.append((rel, node.name, "def", int(node.lineno), is_frozen, int(bool(ast.get_docstring(node))), now))
                elif isinstance(node, ast.ClassDef):
                    sym_rows.append((rel, node.name, "class", int(node.lineno), is_frozen, int(bool(ast.get_docstring(node))), now))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names: imports.add(a.name.split(".")[-1])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.split(".")[-1])
        except SyntaxError as e:
            syn_ok = 0; syn_errs.append(f"{rel}:L{e.lineno}:{e.msg}")
        all_imports[rel] = imports
        files_info.append({"rel": rel, "lines": n_lines, "syntax_ok": syn_ok, "is_frozen": is_frozen,
                           "is_test": is_test, "imports": sorted(imports), "has_doc": has_doc})

    with db.connect(rp) as con:
        con.execute("DELETE FROM repo_files"); con.execute("DELETE FROM repo_symbols")
        for f in files_info:
            con.execute("INSERT INTO repo_files VALUES (?,?,?,?,?,?,?,?)",
                        (f["rel"], f["lines"], f["syntax_ok"], f["is_frozen"], f["is_test"], json.dumps(f["imports"]), f["has_doc"], now))
        con.executemany("INSERT OR REPLACE INTO repo_symbols VALUES (?,?,?,?,?,?,?)", sym_rows)

    fan_in: dict[str, int] = {}
    test_refs: set[str] = set()
    for rel, imps in all_imports.items():
        is_t = rel.startswith("tests/")
        for im in imps:
            fan_in[im] = fan_in.get(im, 0) + 1
            if is_t: test_refs.add(im)

    gaps = []
    for f in files_info:
        stem = Path(f["rel"]).stem
        fi = fan_in.get(stem, 0)
        doc_pen = 0.04 if not f["has_doc"] else 0.0
        if not f["syntax_ok"]:
            gaps.append((f"syntax:{f['rel']}", "syntax_error", "high", f"AST error in {f['rel']}", f"Repair syntax in {f['rel']}", 0.99))
        if f["rel"].startswith("lib/") and stem not in test_refs and not f["is_frozen"]:
            sc = round(min(0.95, 0.56 + min(0.24, fi * 0.04) + min(0.11, f["lines"] / 4000.0) + doc_pen), 2)
            sev = "high" if sc >= 0.78 else ("medium" if sc >= 0.65 else "low")
            gaps.append((f"untested:{f['rel']}", "test_coverage", sev, f"{f['rel']} (fan_in={fi}, {f['lines']}L) untested", f"Add unit test for {stem}", sc))
        if f["lines"] >= 350 and not f["is_frozen"]:
            sc = round(min(0.88, 0.48 + min(0.26, f["lines"] / 2500.0) + min(0.12, fi * 0.02)), 2)
            sev = "high" if f["lines"] >= 700 else "medium"
            gaps.append((f"large:{f['rel']}", "complexity", sev, f"{f['rel']} has {f['lines']}L (fan_in={fi})", f"Split {stem} into cohesive modules", sc))
        if f["rel"].startswith("lib/") and fi == 0 and not f["is_frozen"]:
            gaps.append((f"orphan:{f['rel']}", "orphan_module", "medium", f"{f['rel']} has fan_in=0", f"Wire {stem} or retire cleanly", round(0.62 + doc_pen, 2)))

    with db.connect(rp) as con:
        for gk, cat, sev, ev, sug, sc in gaps:
            con.execute(
                "INSERT INTO capability_gaps(gap_key,category,severity,evidence,suggested_build,score,status,updated_at) "
                "VALUES (?,?,?,?,?,?,'proposed',?) ON CONFLICT(gap_key) DO UPDATE SET "
                "severity=excluded.severity, evidence=excluded.evidence, suggested_build=excluded.suggested_build, "
                "score=excluded.score, updated_at=excluded.updated_at", (gk, cat, sev, ev, sug, sc, now))
        active_untested = {g[0] for g in gaps if g[0].startswith("untested:")}
        for (gk,) in con.execute("SELECT gap_key FROM capability_gaps WHERE status='proposed' AND gap_key LIKE 'untested:%'").fetchall():
            if gk not in active_untested:
                con.execute("UPDATE capability_gaps SET status='covered_by_test', updated_at=? WHERE gap_key=?", (now, gk))
    return {"files": len(files_info), "symbols": len(sym_rows), "syntax_errors": syn_errs,
            "gaps_detected": len(gaps), "top_gaps": [g[0] for g in sorted(gaps, key=lambda x: -x[5])[:5]]}

def top_gaps(root: Path | None = None, limit: int = 8) -> list[dict[str, Any]]:
    rp = cfg.repo_root(root); db.init_db(rp)
    with db.connect(rp) as con:
        rows = con.execute("SELECT gap_key,category,severity,evidence,suggested_build,score,status FROM capability_gaps WHERE status='proposed' ORDER BY score DESC, severity DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
