"""Phase 3 deterministic & cached repo scanners (AST, scope lint, hygiene, self-model)."""
from __future__ import annotations

import ast
import builtins
import json
import time
from pathlib import Path
from typing import Any

SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "state", "logs", "group_cycle", "backups"}
_BUILTINS = set(dir(builtins)) | {"__name__", "__file__", "__doc__", "__package__", "__spec__", "__cached__"}


def _iter_active_py(root: Path) -> list[Path]:
    out: list[Path] = []
    for sub in ("bin", "lib"):
        d = root / sub
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.py")):
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            bn = p.name
            if ".bak" in bn or bn.startswith("_p2_b") or bn.endswith(".tmp"):
                continue
            out.append(p)
    return out


def scan_syntax_and_ast(root: str | Path, use_cache: bool = True) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    cp = rp / "state" / "syntax_cache.json"
    cache: dict[str, Any] = {}
    if use_cache and cp.is_file():
        try:
            cache = json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    files = _iter_active_py(rp)
    errors: list[dict[str, Any]] = []
    ok_count = 0
    nc: dict[str, Any] = {}
    for fp in files:
        rel = fp.relative_to(rp).as_posix()
        try:
            st = fp.stat()
            sig = f"{st.st_mtime_ns}:{st.st_size}"
        except OSError:
            sig = ""
        ent = cache.get(rel) if use_cache else None
        if isinstance(ent, dict) and ent.get("sig") == sig and ent.get("ok") is True:
            ok_count += 1
            nc[rel] = ent
            continue
        try:
            src_txt = fp.read_text(encoding="utf-8", errors="strict")
            ast.parse(src_txt, filename=rel)
            compile(src_txt, rel, "exec")
            ok_count += 1
            if sig:
                nc[rel] = {"sig": sig, "ok": True}
        except SyntaxError as exc:
            errors.append({"file": rel, "line": int(exc.lineno or 0), "col": int(exc.offset or 0), "type": "SyntaxError", "msg": str(exc.msg or exc)})
        except Exception as exc:
            errors.append({"file": rel, "line": 0, "col": 0, "type": type(exc).__name__, "msg": str(exc)})
    if use_cache:
        try:
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps(nc, separators=(",", ":")), encoding="utf-8")
        except Exception:
            pass
    return {"ok": len(errors) == 0, "total": len(files), "ok_count": ok_count, "errors": errors}


class _ScopeVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scopes: list[set[str]] = [set(_BUILTINS)]
        self.undef: list[tuple[int, str]] = []

    def _bind(self, node: ast.AST) -> None:
        if isinstance(node, ast.Name):
            self.scopes[-1].add(node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for e in node.elts:
                self._bind(e)
        elif isinstance(node, ast.Starred):
            self._bind(node.value)

    def _bound(self, name: str) -> bool:
        return any(name in s for s in reversed(self.scopes))

    def visit_Import(self, n: ast.Import) -> None:
        for a in n.names:
            self.scopes[-1].add(a.asname or a.name.split(".")[0])

    def visit_ImportFrom(self, n: ast.ImportFrom) -> None:
        for a in n.names:
            if a.name != "*":
                self.scopes[-1].add(a.asname or a.name)

    def visit_Global(self, n: ast.Global) -> None:
        self.scopes[-1].update(n.names)

    def visit_Nonlocal(self, n: ast.Nonlocal) -> None:
        self.scopes[-1].update(n.names)

    def visit_Assign(self, n: ast.Assign) -> None:
        self.visit(n.value)
        for t in n.targets:
            self._bind(t)

    def visit_AnnAssign(self, n: ast.AnnAssign) -> None:
        if n.value:
            self.visit(n.value)
        self._bind(n.target)

    def visit_AugAssign(self, n: ast.AugAssign) -> None:
        self.visit(n.value)
        self._bind(n.target)

    def visit_NamedExpr(self, n: ast.NamedExpr) -> None:
        self.visit(n.value)
        self._bind(n.target)

    def visit_For(self, n: ast.For) -> None:
        self.visit(n.iter)
        self._bind(n.target)
        for s in n.body + n.orelse:
            self.visit(s)

    def visit_AsyncFor(self, n: ast.AsyncFor) -> None:
        self.visit_For(n)  # type: ignore[arg-type]

    def visit_With(self, n: ast.With) -> None:
        for it in n.items:
            self.visit(it.context_expr)
            if it.optional_vars:
                self._bind(it.optional_vars)
        for s in n.body:
            self.visit(s)

    def visit_AsyncWith(self, n: ast.AsyncWith) -> None:
        self.visit_With(n)  # type: ignore[arg-type]

    def visit_ExceptHandler(self, n: ast.ExceptHandler) -> None:
        if n.type:
            self.visit(n.type)
        if n.name:
            self.scopes[-1].add(n.name)
        for s in n.body:
            self.visit(s)

    def _visit_func(self, n: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scopes[-1].add(n.name)
        for d in n.decorator_list + n.args.defaults:
            self.visit(d)
        for d in n.args.kw_defaults:
            if d is not None:
                self.visit(d)
        loc = {a.arg for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs}
        if n.args.vararg:
            loc.add(n.args.vararg.arg)
        if n.args.kwarg:
            loc.add(n.args.kwarg.arg)
        self.scopes.append(loc)
        for s in n.body:
            self.visit(s)
        self.scopes.pop()

    def visit_FunctionDef(self, n: ast.FunctionDef) -> None:
        self._visit_func(n)

    def visit_AsyncFunctionDef(self, n: ast.AsyncFunctionDef) -> None:
        self._visit_func(n)

    def visit_ClassDef(self, n: ast.ClassDef) -> None:
        self.scopes[-1].add(n.name)
        for b in n.bases + n.decorator_list:
            self.visit(b)
        for kw in n.keywords:
            self.visit(kw.value)
        self.scopes.append(set())
        for s in n.body:
            self.visit(s)
        self.scopes.pop()

    def visit_Lambda(self, n: ast.Lambda) -> None:
        loc = {a.arg for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs}
        if n.args.vararg:
            loc.add(n.args.vararg.arg)
        if n.args.kwarg:
            loc.add(n.args.kwarg.arg)
        self.scopes.append(loc)
        self.visit(n.body)
        self.scopes.pop()

    def _comp(self, gens: list[ast.comprehension], exprs: list[ast.AST]) -> None:
        self.scopes.append(set())
        for g in gens:
            self.visit(g.iter)
            self._bind(g.target)
            for c in g.ifs:
                self.visit(c)
        for e in exprs:
            self.visit(e)
        self.scopes.pop()

    def visit_ListComp(self, n: ast.ListComp) -> None:
        self._comp(n.generators, [n.elt])

    def visit_SetComp(self, n: ast.SetComp) -> None:
        self._comp(n.generators, [n.elt])

    def visit_GeneratorExp(self, n: ast.GeneratorExp) -> None:
        self._comp(n.generators, [n.elt])

    def visit_DictComp(self, n: ast.DictComp) -> None:
        self._comp(n.generators, [n.key, n.value])

    def visit_Name(self, n: ast.Name) -> None:
        if isinstance(n.ctx, ast.Load) and not self._bound(n.id):
            self.undef.append((int(getattr(n, "lineno", 0) or 0), n.id))


def _lint_one_file(fp: Path, rel: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(fp.read_text(encoding="utf-8", errors="replace"), filename=rel)
    except SyntaxError:
        return []
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)):
        return []
    vis = _ScopeVisitor()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            vis.scopes[0].add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    vis.scopes[0].add(t.id)
    vis.visit(tree)
    seen: set[tuple[int, str]] = set()
    issues: list[dict[str, Any]] = []
    for ln, name in vis.undef:
        if (ln, name) not in seen:
            seen.add((ln, name))
            issues.append({"file": rel, "line": ln, "name": name})
    return issues


def scan_undefined_names(root: str | Path, use_cache: bool = True) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    cp = rp / "state" / "lint_cache.json"
    cache: dict[str, Any] = {}
    if use_cache and cp.is_file():
        try:
            cache = json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    files = _iter_active_py(rp)
    nc: dict[str, Any] = {}
    hits = misses = 0
    issues: list[dict[str, Any]] = []
    for fp in files:
        rel = fp.relative_to(rp).as_posix()
        st = fp.stat()
        sig = f"{st.st_mtime_ns}:{st.st_size}"
        ent = cache.get(rel)
        if use_cache and isinstance(ent, dict) and ent.get("sig") == sig:
            hits += 1
            fi = ent.get("issues", [])
        else:
            misses += 1
            fi = _lint_one_file(fp, rel)
        nc[rel] = {"sig": sig, "issues": fi}
        issues.extend(fi)
    try:
        cp.parent.mkdir(parents=True, exist_ok=True)
        tmp = cp.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(nc, indent=1), encoding="utf-8")
        tmp.replace(cp)
    except Exception:
        pass
    return {"total_files": len(files), "cache_hits": hits, "cache_misses": misses, "issue_count": len(issues), "issues": issues}


def scan_hygiene_and_dead_code(root: str | Path) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    baks = [p.relative_to(rp).as_posix() for sub in ("bin", "lib") if (rp / sub).is_dir() for p in sorted((rp / sub).rglob("*")) if p.is_file() and ".bak" in p.name]
    mi: dict[str, Any] = {}
    try:
        import repo_self_model as rsm
        m = rsm.load_or_build_self_model(rp)
        mi = {
            "module_count": len(m.get("modules", {})),
            "edge_count": int(m.get("edge_count", 0)),
            "orphan_libs": m.get("orphan_libs", []),
            "top_hubs": m.get("top_hubs", [])[:8],
            "largest_modules": m.get("largest_modules", [])[:8],
            "repeated_symbols": m.get("repeated_symbols", [])[:15],
        }
    except Exception as exc:
        mi = {"error": f"{type(exc).__name__}: {exc}"}
    return {"bak_files": baks, "bak_count": len(baks), "self_model": mi}


def run_full_repo_scan(root: str | Path, use_cache: bool = True) -> dict[str, Any]:
    t0 = time.monotonic()
    rp = Path(root).expanduser().resolve()
    syn = scan_syntax_and_ast(rp)
    lint = scan_undefined_names(rp, use_cache=use_cache)
    hyg = scan_hygiene_and_dead_code(rp)
    frz: dict[str, Any] = {"ok": None}
    try:
        import cycle_controller as p2
        frz = p2.check_frozen_region(str(rp / "bin" / "gharness.py"))
    except Exception as exc:
        frz = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    res = {"root": str(rp), "duration_ms": int((time.monotonic() - t0) * 1000), "frozen": frz, "syntax": syn, "lint": lint, "hygiene": hyg}
    try:
        out = rp / "state" / "latest_repo_scan.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(res, indent=1), encoding="utf-8")
        tmp.replace(out)
    except Exception:
        pass
    return res
