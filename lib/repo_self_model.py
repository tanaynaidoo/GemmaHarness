from __future__ import annotations
import ast, hashlib, json, time
from pathlib import Path
from typing import Any, Dict, List, Optional

def detect_harness_root(root: Optional[str] = None) -> Path:
    if root: return Path(root).resolve()
    h = Path(__file__).resolve()
    for c in (h.parent.parent, Path.home() / "Gemini" / "harness", Path(".")):
        if (c / "bin" / "gharness.py").is_file(): return c.resolve()
    return h.parent.parent.resolve()

def _iter_py(rp: Path) -> List[Path]:
    out = []
    for sub in ("bin", "lib"):
        d = rp / sub
        if d.is_dir():
            out.extend(p for p in sorted(d.glob("*.py")) if not p.name.startswith("_p2_b") and ".bak" not in p.name)
    return out

def _extract_deps(tree: ast.AST, libs: set) -> List[str]:
    deps = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                ps = a.name.split(".")
                c = ps[1] if ps[0] == "lib" and len(ps) > 1 else ps[0]
                if c in libs: deps.add(c)
        elif isinstance(n, ast.ImportFrom):
            ps = (n.module or "").split(".")
            if ps == ["lib"]: deps.update(a.name for a in n.names if a.name in libs)
            else:
                c = ps[1] if len(ps) > 1 and ps[0] == "lib" else ps[0]
                if c in libs: deps.add(c)
    return sorted(deps)

def build_repo_self_model(root: Optional[str] = None, use_cache: bool = True) -> Dict[str, Any]:
    rp = detect_harness_root(root)
    files = _iter_py(rp)
    libs = {p.stem for p in files if p.parent.name == "lib"}
    fp_h = hashlib.sha256("\n".join(f"{p.relative_to(rp).as_posix()}:{p.stat().st_size}:{int(p.stat().st_mtime_ns)}" for p in files).encode()).hexdigest()[:16]
    cf = rp / "state" / "repo_self_model.json"
    if use_cache and cf.is_file():
        try:
            c = json.loads(cf.read_text(encoding="utf-8"))
            if c.get("fingerprint") == fp_h:
                c["cache_hit"] = True
                return c
        except Exception: pass
    mods, errs, syms = {}, [], {}
    for p in files:
        rel = p.relative_to(rp).as_posix()
        txt = p.read_text(encoding="utf-8", errors="replace")
        deps, defs = [], []
        try:
            tr = ast.parse(txt, filename=rel)
            deps = [d for d in _extract_deps(tr, libs) if d != p.stem]
            for n in tr.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    defs.append(n.name); syms.setdefault(n.name, []).append(rel)
        except SyntaxError as e:
            errs.append({"file": rel, "lineno": e.lineno, "msg": str(e.msg)})
        mods[rel] = {"stem": p.stem, "lines": len(txt.splitlines()), "deps": deps, "defs": defs}
    rev = {r: [] for r in mods}
    s2r = {m["stem"]: r for r, m in mods.items() if r.startswith("lib/")}
    for r, m in mods.items():
        for d in m["deps"]:
            if d in s2r: rev[s2r[d]].append(r)
    for r, cs in rev.items(): mods[r]["imported_by"] = sorted(set(cs))
    orphans = sorted(r for r in mods if r.startswith("lib/") and not mods[r]["imported_by"])
    hubs = sorted(((len(m["imported_by"]), r) for r, m in mods.items()), reverse=True)[:8]
    heavy = sorted(((m["lines"], r) for r, m in mods.items()), reverse=True)[:8]
    model = {"schema": "p3_repo_self_model_v1", "generated_at": int(time.time()), "root": str(rp),
             "fingerprint": fp_h, "cache_hit": False, "module_count": len(mods),
             "edge_count": sum(len(m["deps"]) for m in mods.values()), "syntax_errors": errs,
             "orphan_libs": orphans, "top_hubs": [{"file": r, "dependents": c} for c, r in hubs if c > 0],
             "largest_modules": [{"file": r, "lines": ln} for ln, r in heavy],
             "repeated_symbols": sorted(k for k, v in syms.items() if len(v) > 2 and not k.startswith("_"))[:15],
             "modules": mods}
    try:
        cf.parent.mkdir(parents=True, exist_ok=True)
        cf.write_text(json.dumps(model, indent=2), encoding="utf-8")
    except Exception: pass
    return model

def summarize_self_model(m: Dict[str, Any]) -> str:
    hubs = ", ".join(f"{h['file']}({h['dependents']})" for h in m.get("top_hubs", [])[:5])
    heavy = ", ".join(f"{h['file']}:{h['lines']}L" for h in m.get("largest_modules", [])[:4])
    orps = ", ".join(m.get("orphan_libs", [])[:8])
    return (f"SELF_MODEL mods={m.get('module_count')} edges={m.get('edge_count')} "
            f"ast_err={len(m.get('syntax_errors', []))} orphans={len(m.get('orphan_libs', []))} "
            f"cache={m.get('cache_hit')}\nHUBS: {hubs}\nHEAVY: {heavy}\nORPHANS_HEAD: {orps}")
