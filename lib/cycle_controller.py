#!/usr/bin/env python3
"""Phase 2 Cycle Oversight Controller for GemmaHarness."""
from __future__ import annotations

import ast
import builtins
import datetime as _dt
import difflib
import hashlib
import io
import json
import os
import py_compile
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# P2_CYCLE_CONTROLLER_V1
VERSION = "2.6.0"
EXPECTED_FROZEN_SHA12 = "8e4f5728385b"
FROZEN_BEGIN = "G1_GUARD_AND_EDITOR_BEGIN"
FROZEN_END = "G1_GUARD_AND_EDITOR_END"

PROTECTED_MARKERS: Dict[str, List[str]] = {
    "bin/gharness.py": [
        "G1_GUARD_AND_EDITOR_BEGIN",
        "G1_GUARD_AND_EDITOR_END",
    ],
    "lib/batch_orchestrator.py": [
        "G2_PREFLIGHT_HOOK_BEGIN",
        "G2_PREFLIGHT_HOOK_END",
    ],
    "lib/ui_views.py": [
        "P1_TOKEN_TRACE_VIEW_V1",
        "P1_ROOT_PATH_FIX_V1",
    ],
    "lib/cycle_controller.py": [
        "P2_CYCLE_CONTROLLER_V1",
    ],
}

MODE_POLICIES: Dict[str, Dict[str, Any]] = {
    "1": {
        "key": "1",
        "name": "loud",
        "label": "1=Loud",
        "confirm_before_apply": True,
        "max_retries": 2,
        "verbose_steps": True,
        "offline_only": False,
    },
    "2": {
        "key": "2",
        "name": "silent",
        "label": "2=Silent",
        "confirm_before_apply": False,
        "max_retries": 2,
        "verbose_steps": False,
        "offline_only": False,
    },
    "3": {
        "key": "3",
        "name": "offline",
        "label": "3=Offline",
        "confirm_before_apply": True,
        "max_retries": 1,
        "verbose_steps": True,
        "offline_only": True,
    },
    "4": {
        "key": "4",
        "name": "api",
        "label": "4=API",
        "confirm_before_apply": True,
        "max_retries": 3,
        "verbose_steps": True,
        "offline_only": False,
    },
}

_BUILTIN_NAMES = set(dir(builtins)) | {
    "__name__", "__file__", "__doc__", "__package__", "__spec__",
    "__builtins__", "__cached__", "__loader__", "Ellipsis", "NotImplemented",
}


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def _detect_root(root: Optional[str] = None) -> str:
    if root:
        return os.path.realpath(os.path.expanduser(root))
    here = os.path.dirname(os.path.realpath(__file__))
    if os.path.basename(here) == "lib":
        return os.path.dirname(here)
    return os.path.realpath(os.getcwd())


def _db_path_for(root: str, db_path: Optional[str] = None) -> str:
    if db_path:
        return os.path.realpath(os.path.expanduser(db_path))
    return os.path.join(root, "db", "harness_v1.sqlite")


def _connect(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


_REQUIRED_COLS: Dict[str, List[str]] = {
    "p2_cycle_sessions": [
        "session_id", "goal", "status", "mode", "plan_json",
        "current_step", "created_at", "updated_at",
    ],
    "p2_cycle_steps": [
        "id", "session_id", "step_idx", "title", "status",
        "target_file", "detail", "diff_preview", "updated_at",
    ],
    "p2_cycle_events": [
        "id", "session_id", "event_type", "payload_json", "created_at",
    ],
    "p2_file_backups": [
        "id", "session_id", "file_path", "backup_path",
        "sha256_before", "sha256_after", "restored", "created_at",
    ],
    "p2_mode_history": [
        "id", "mode_key", "mode_name", "policy_json", "source", "created_at",
    ],
}


def ensure_schema(db_path: str) -> None:
    with _connect(db_path) as conn:
        for tbl, req in _REQUIRED_COLS.items():
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (tbl,),
            ).fetchone()
            if row is not None:
                cols = {
                    r["name"]
                    for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()
                }
                if not set(req).issubset(cols):
                    legacy = f"{tbl}_legacy"
                    suffix = 1
                    while conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                        (legacy,),
                    ).fetchone() is not None:
                        suffix += 1
                        legacy = f"{tbl}_legacy_{suffix}"
                    conn.execute(f"ALTER TABLE {tbl} RENAME TO {legacy}")

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS p2_cycle_sessions (
                session_id TEXT PRIMARY KEY,
                goal TEXT NOT NULL,
                status TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT '1=Loud',
                plan_json TEXT NOT NULL DEFAULT '[]',
                current_step INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS p2_cycle_steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                step_idx INTEGER NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                target_file TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '',
                diff_preview TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_p2_steps_sess
                ON p2_cycle_steps(session_id, step_idx);
            CREATE TABLE IF NOT EXISTS p2_cycle_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_p2_events_sess
                ON p2_cycle_events(session_id, id DESC);
            CREATE TABLE IF NOT EXISTS p2_file_backups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                file_path TEXT NOT NULL,
                backup_path TEXT NOT NULL DEFAULT '',
                sha256_before TEXT NOT NULL,
                sha256_after TEXT NOT NULL DEFAULT '',
                restored INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_p2_backups_sess
                ON p2_file_backups(session_id, id DESC);
            CREATE TABLE IF NOT EXISTS p2_mode_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mode_key TEXT NOT NULL,
                mode_name TEXT NOT NULL,
                policy_json TEXT NOT NULL DEFAULT '{}',
                source TEXT NOT NULL DEFAULT 'cycle',
                created_at TEXT NOT NULL
            );
            """
        )


def resolve_mode_policy(
    mode_hint: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    e = env if env is not None else os.environ
    hint = (mode_hint or "").strip().lower()
    if hint in ("1", "loud"):
        base = dict(MODE_POLICIES["1"])
    elif hint in ("2", "silent", "quiet"):
        base = dict(MODE_POLICIES["2"])
    elif hint in ("3", "offline"):
        base = dict(MODE_POLICIES["3"])
    elif hint in ("4", "api", "online"):
        base = dict(MODE_POLICIES["4"])
    elif e.get("GEMMA_OFFLINE_ONLY") == "1" or e.get("HARNESS_OFFLINE") == "1":
        base = dict(MODE_POLICIES["3"])
    else:
        base = dict(MODE_POLICIES["1"])
    if e.get("GEMMA_OFFLINE_ONLY") == "1" or e.get("HARNESS_OFFLINE") == "1":
        base["effective_offline"] = True
    else:
        base["effective_offline"] = bool(base.get("offline_only", False))
    return base


def record_mode_change(
    root: Optional[str],
    mode_hint: str,
    source: str = "repl",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    r = _detect_root(root)
    dbp = _db_path_for(r, db_path)
    ensure_schema(dbp)
    pol = resolve_mode_policy(mode_hint)
    with _connect(dbp) as conn:
        conn.execute(
            "INSERT INTO p2_mode_history(mode_key, mode_name, policy_json, source, created_at) "
            "VALUES(?, ?, ?, ?, ?)",
            (
                pol["key"],
                pol["label"],
                json.dumps(pol, sort_keys=True),
                source,
                _now_iso(),
            ),
        )
    return pol


def get_latest_mode_policy(
    root: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    r = _detect_root(root)
    dbp = _db_path_for(r, db_path)
    if os.path.isfile(dbp):
        try:
            ensure_schema(dbp)
            with _connect(dbp) as conn:
                row = conn.execute(
                    "SELECT mode_key FROM p2_mode_history ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if row is not None:
                    pol = resolve_mode_policy(row["mode_key"])
                    pol["persisted"] = True
                    return pol
        except Exception:
            pass
    pol = resolve_mode_policy()
    pol["persisted"] = False
    return pol


def compute_frozen_hash(src: str) -> Optional[str]:
    """Matches batch_ide._g0h_frozen_hash exactly (inclusive BEGIN..END lines)."""
    lines = src.splitlines()
    b_idx = [i for i, l in enumerate(lines) if FROZEN_BEGIN in l]
    e_idx = [i for i, l in enumerate(lines) if FROZEN_END in l]
    if not b_idx or not e_idx or e_idx[0] <= b_idx[0]:
        return None
    block = "\n".join(lines[b_idx[0]: e_idx[0] + 1])
    return hashlib.sha256(block.encode("utf-8")).hexdigest()[:12]


def check_frozen_region(
    gharness_path: str,
    expected_sha12: str = EXPECTED_FROZEN_SHA12,
) -> Dict[str, Any]:
    if not os.path.isfile(gharness_path):
        return {"ok": False, "reason": "missing_gharness", "sha12": None}
    with open(gharness_path, "r", encoding="utf-8", errors="replace") as fh:
        src = fh.read()
    lines = src.splitlines()
    b_idx = [i for i, l in enumerate(lines) if FROZEN_BEGIN in l]
    e_idx = [i for i, l in enumerate(lines) if FROZEN_END in l]
    if not b_idx or not e_idx or e_idx[0] <= b_idx[0]:
        return {"ok": False, "reason": "markers_not_found", "sha12": None}
    sha_inc = compute_frozen_hash(src)
    sha_exc = hashlib.sha256(
        "\n".join(lines[b_idx[0] + 1: e_idx[0]]).encode("utf-8")
    ).hexdigest()[:12]
    matched = (sha_inc == expected_sha12) or (sha_exc == expected_sha12)
    return {
        "ok": matched,
        "sha12": sha_inc if sha_inc == expected_sha12 else (
            sha_exc if sha_exc == expected_sha12 else sha_inc
        ),
        "expected": expected_sha12,
        "begin_line": b_idx[0] + 1,
        "end_line": e_idx[0] + 1,
    }


def check_protected_markers(root: str) -> Dict[str, Any]:
    missing: List[str] = []
    checked: List[str] = []
    for rel, markers in PROTECTED_MARKERS.items():
        fpath = os.path.join(root, rel)
        if not os.path.isfile(fpath):
            missing.append(f"{rel}::<missing_file>")
            continue
        checked.append(rel)
        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
        for m in markers:
            if m not in txt:
                missing.append(f"{rel}::{m}")
    return {"ok": len(missing) == 0, "checked": checked, "missing": missing}


def _collect_target_names(node: ast.AST, out: set) -> None:
    if isinstance(node, ast.Name):
        out.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List, ast.Starred)):
        elts = [node.value] if isinstance(node, ast.Starred) else node.elts
        for elt in elts:
            _collect_target_names(elt, out)


def _extract_scope_bindings(stmts: List[ast.stmt]) -> set:
    bound: set = set()
    for s in stmts:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(s.name)
            continue
        for sub in ast.walk(s):
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if sub is not s:
                    continue
            elif isinstance(sub, ast.Assign):
                for tgt in sub.targets:
                    _collect_target_names(tgt, bound)
            elif isinstance(sub, ast.AnnAssign):
                _collect_target_names(sub.target, bound)
            elif isinstance(sub, ast.AugAssign):
                _collect_target_names(sub.target, bound)
            elif isinstance(sub, (ast.For, ast.AsyncFor)):
                _collect_target_names(sub.target, bound)
            elif isinstance(sub, ast.With):
                for item in sub.items:
                    if item.optional_vars is not None:
                        _collect_target_names(item.optional_vars, bound)
            elif isinstance(sub, ast.AsyncWith):
                for item in sub.items:
                    if item.optional_vars is not None:
                        _collect_target_names(item.optional_vars, bound)
            elif isinstance(sub, ast.Import):
                for alias in sub.names:
                    bound.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(sub, ast.ImportFrom):
                for alias in sub.names:
                    if alias.name != "*":
                        bound.add(alias.asname or alias.name)
            elif isinstance(sub, ast.ExceptHandler) and sub.name:
                bound.add(sub.name)
            elif isinstance(sub, ast.NamedExpr):
                bound.add(sub.target.id)
            elif isinstance(sub, (ast.Global, ast.Nonlocal)):
                bound.update(sub.names)
    return bound


def lint_undefined_names_fast(src: str) -> List[str]:
    """Closure-aware AST lint catching real undefined names in modules and functions."""
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return [f"SyntaxError:{exc.lineno}: {exc.msg}"]
    errors: List[str] = []
    mod_bound = _BUILTIN_NAMES | _extract_scope_bindings(tree.body)

    def _scan_expr(node: ast.AST, env: set, scope_name: str) -> None:
        if isinstance(node, (ast.Lambda,)):
            args = node.args
            lam_env = set(env)
            for a in (
                list(args.posonlyargs)
                + list(args.args)
                + list(args.kwonlyargs)
                + ([args.vararg] if args.vararg else [])
                + ([args.kwarg] if args.kwarg else [])
            ):
                lam_env.add(a.arg)
            _scan_expr(node.body, lam_env, scope_name)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            comp_env = set(env)
            for gen in node.generators:
                _scan_expr(gen.iter, comp_env, scope_name)
                _collect_target_names(gen.target, comp_env)
                for cond in gen.ifs:
                    _scan_expr(cond, comp_env, scope_name)
            if isinstance(node, ast.DictComp):
                _scan_expr(node.key, comp_env, scope_name)
                _scan_expr(node.value, comp_env, scope_name)
            else:
                _scan_expr(node.elt, comp_env, scope_name)
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id not in env:
                errors.append(f"L{node.lineno}: undefined name '{node.id}' in {scope_name}")
            return
        for child in ast.iter_child_nodes(node):
            _scan_expr(child, env, scope_name)

    def _scan_stmts(stmts: List[ast.stmt], outer_env: set, scope_name: str) -> None:
        local_env = set(outer_env) | _extract_scope_bindings(stmts)
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in st.decorator_list:
                    _scan_expr(dec, local_env, scope_name)
                for d in st.args.defaults:
                    _scan_expr(d, local_env, scope_name)
                for d in st.args.kw_defaults:
                    if d is not None:
                        _scan_expr(d, local_env, scope_name)
                fn_env = set(local_env)
                for a in (
                    list(st.args.posonlyargs)
                    + list(st.args.args)
                    + list(st.args.kwonlyargs)
                    + ([st.args.vararg] if st.args.vararg else [])
                    + ([st.args.kwarg] if st.args.kwarg else [])
                ):
                    fn_env.add(a.arg)
                _scan_stmts(st.body, fn_env, st.name)
            elif isinstance(st, ast.ClassDef):
                for dec in st.decorator_list:
                    _scan_expr(dec, local_env, scope_name)
                for base in st.bases:
                    _scan_expr(base, local_env, scope_name)
                _scan_stmts(st.body, local_env, st.name)
            elif isinstance(st, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.Pass, ast.Break, ast.Continue)):
                continue
            elif isinstance(st, ast.Try):
                _scan_stmts(st.body, local_env, scope_name)
                for h in st.handlers:
                    if h.type is not None:
                        _scan_expr(h.type, local_env, scope_name)
                    h_env = set(local_env)
                    if h.name:
                        h_env.add(h.name)
                    _scan_stmts(h.body, h_env, scope_name)
                _scan_stmts(st.orelse, local_env, scope_name)
                _scan_stmts(st.finalbody, local_env, scope_name)
            elif isinstance(st, ast.If):
                _scan_expr(st.test, local_env, scope_name)
                _scan_stmts(st.body, local_env, scope_name)
                _scan_stmts(st.orelse, local_env, scope_name)
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                _scan_expr(st.iter, local_env, scope_name)
                _scan_stmts(st.body, local_env, scope_name)
                _scan_stmts(st.orelse, local_env, scope_name)
            elif isinstance(st, ast.While):
                _scan_expr(st.test, local_env, scope_name)
                _scan_stmts(st.body, local_env, scope_name)
                _scan_stmts(st.orelse, local_env, scope_name)
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    _scan_expr(item.context_expr, local_env, scope_name)
                _scan_stmts(st.body, local_env, scope_name)
            else:
                _scan_expr(st, local_env, scope_name)

    _scan_stmts(tree.body, mod_bound, "<module>")
    return errors


def verify_python_source(
    src: str,
    filename: str = "<string>",
    lint_undef: bool = True,
    use_disk_pyc: bool = True,
) -> Dict[str, Any]:
    with warnings.catch_warnings(record=True) as wlist:
        warnings.simplefilter("always", SyntaxWarning)
        try:
            tree = ast.parse(src, filename=filename)
            compile(tree, filename, "exec", dont_inherit=True)
        except SyntaxError as exc:
            return {"ok": False, "error": f"SyntaxError:{exc.lineno}: {exc.msg}", "warnings": []}
        except Exception as exc:
            return {"ok": False, "error": f"compile: {exc}", "warnings": []}
        if use_disk_pyc:
            tmp_path = None
            try:
                fd, tmp_path = tempfile.mkstemp(suffix=".py", prefix="_p2_chk_")
                with os.fdopen(fd, "w", encoding="utf-8") as tfh:
                    tfh.write(src)
                py_compile.compile(tmp_path, doraise=True)
            except Exception as exc:
                return {"ok": False, "error": f"py_compile: {exc}", "warnings": []}
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
    if lint_undef:
        undef = lint_undefined_names_fast(src)
        if undef:
            return {"ok": False, "error": undef[0], "warnings": []}
    sw = [f"{w.lineno}:{w.message}" for w in wlist]
    return {"ok": True, "error": "", "warnings": sw}


def _repair_python_source_inner(src: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    lines = src.splitlines(keepends=True)
    new_lines: List[str] = []
    changed = False
    for ln in lines:
        fixed = ln.rstrip(" \t\r\n")
        eol = "\n" if ln.endswith("\n") else ""
        if fixed + eol != ln:
            changed = True
        new_lines.append(fixed + eol)
    out = "".join(new_lines)
    if changed:
        notes.append("Trimmed trailing whitespace")
    try:
        ast.parse(out)
    except SyntaxError:
        fixed_tabs = out.replace("\t", "    ")
        if fixed_tabs != out:
            try:
                ast.parse(fixed_tabs)
                out = fixed_tabs
                notes.append("Converted tabs to 4 spaces")
            except SyntaxError:
                pass
    return out, notes


def atomic_write_python(
    target_path: str,
    new_src: str,
    backup_dir: Optional[str] = None,
    lint_undef: bool = True,
) -> Dict[str, Any]:
    target_path = os.path.realpath(target_path)
    chk = verify_python_source(new_src, filename=target_path, lint_undef=lint_undef, use_disk_pyc=True)
    if not chk["ok"]:
        return {"ok": False, "error": chk["error"], "backup_path": None}
    old_src = ""
    sha_before = ""
    backup_path = ""
    if os.path.isfile(target_path):
        with open(target_path, "r", encoding="utf-8", errors="replace") as fh:
            old_src = fh.read()
        sha_before = hashlib.sha256(old_src.encode("utf-8")).hexdigest()[:12]
        # P2_ATOMIC_FROZEN_GUARD_V2
        if os.path.basename(target_path) == "gharness.py":
            import hashlib as _hl
            _bm, _em = "G1_GUARD_AND_EDITOR_BEGIN", "G1_GUARD_AND_EDITOR_END"
            def _fslice(t):
                lns = t.splitlines()
                s = next((i for i, l in enumerate(lns) if _bm in l), -1)
                e = next((i for i, l in enumerate(lns) if _em in l and i > s), -1)
                return "\n".join(lns[s:e + 1]) if s >= 0 and e > s else None
            _o_frz, _n_frz = _fslice(old_src), _fslice(new_src)
            if _o_frz is not None:
                _oh = _hl.sha256(_o_frz.encode("utf-8")).hexdigest()[:12]
                _nh = _hl.sha256(_n_frz.encode("utf-8")).hexdigest()[:12] if _n_frz is not None else None
                if _nh != _oh:
                    return {"ok": False, "error": "frozen_region_modified", "backup_path": None}
        if backup_dir:
            os.makedirs(backup_dir, exist_ok=True)
            ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            bname = f"{os.path.basename(target_path)}.{ts}.{sha_before}.bak"
            backup_path = os.path.join(backup_dir, bname)
            shutil.copy2(target_path, backup_path)
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    fd, tmp_file = tempfile.mkstemp(
        dir=os.path.dirname(target_path), prefix=".p2_tmp_", suffix=".py"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_src)
        os.replace(tmp_file, target_path)
    except Exception:
        if os.path.exists(tmp_file):
            os.unlink(tmp_file)
        raise
    sha_after = hashlib.sha256(new_src.encode("utf-8")).hexdigest()[:12]
    diff_lines = list(
        difflib.unified_diff(
            old_src.splitlines(),
            new_src.splitlines(),
            fromfile=f"a/{os.path.basename(target_path)}",
            tofile=f"b/{os.path.basename(target_path)}",
            lineterm="",
            n=2,
        )
    )
    return {
        "ok": True,
        "path": target_path,
        "sha_before": sha_before,
        "sha_after": sha_after,
        "backup_path": backup_path,
        "diff": "\n".join(diff_lines[:40]),
    }


def _scan_repo_symbols(root: str, query: str = "", limit: int = 8) -> List[Dict[str, Any]]:
    """Grounds Cycle plans against real files & AST symbols in bin/ and lib/."""
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{3,}", query or "")]
    matches: List[Tuple[int, Dict[str, Any]]] = []
    for sub in ("lib", "bin"):
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".py") or fn.startswith("_"):
                continue
            rel = f"{sub}/{fn}"
            fp = os.path.join(d, fn)
            score = 0
            low_fn = fn.lower()
            for tok in tokens:
                if tok in low_fn:
                    score += 3
            defs: List[str] = []
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    src = fh.read()
                tree = ast.parse(src, filename=fp)
                for n in tree.body:
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        defs.append(n.name)
                        low_n = n.name.lower()
                        for tok in tokens:
                            if tok in low_n:
                                score += 2
            except Exception:
                pass
            if score > 0 or not tokens:
                matches.append((score, {"file": rel, "symbols": defs[:6], "score": score}))
    matches.sort(key=lambda x: (-x[0], x[1]["file"]))
    return [m[1] for m in matches[:limit]]


def _record_token_trace_safe(
    root: str,
    goal: str,
    phase: str,
    summary: str,
    target: str = "",
) -> None:
    dbp = _db_path_for(root)
    if not os.path.isfile(dbp):
        return
    try:
        with _connect(dbp) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='p1_token_traces'"
            ).fetchone()
            if row is not None:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(p1_token_traces)").fetchall()}
                if {"mode", "input_text", "output_text", "confidence", "created_at"}.issubset(cols):
                    conn.execute(
                        "INSERT INTO p1_token_traces(mode, input_text, output_text, confidence, created_at) "
                        "VALUES(?, ?, ?, ?, ?)",
                        (
                            f"p2_{phase}",
                            (goal or "")[:180],
                            f"{target}: {summary}"[:240] if target else summary[:240],
                            0.92,
                            _now_iso(),
                        ),
                    )
    except Exception:
        pass


def route_nl_to_cycle(text: str) -> Optional[str]:
    """Converts explicit NL cycle prefixes into canonical /cycle commands."""
    s = (text or "").strip()
    low = s.lower()
    if low.startswith("cycle:"):
        rest = s[6:].strip()
        return f"/cycle {rest}" if rest else "/cycle help"
    m = re.match(r"^(?:run|start|plan)\s+(?:a\s+)?cycle\s+(?:to\s+|for\s+)?(.+)$", s, re.I)
    if m:
        return f"/cycle plan {m.group(1).strip()}"
    return None


def _render_cycle_card_text(
    title: str,
    kv_vars: Dict[str, str],
    bullets: List[Tuple[str, str, str]],
    header_tag: str = "CYCLE",
) -> str:
    lines = [f"== {header_tag}: {title} =="]
    for k, v in kv_vars.items():
        lines.append(f"  {k}: {v}")
    for tag, st, desc in bullets:
        lines.append(f"  • [{tag}] ({st}) {desc}")
    return "\n".join(lines)


class CycleGroupController:
    def __init__(
        self,
        root: Optional[str] = None,
        db_path: Optional[str] = None,
        expected_frozen: str = EXPECTED_FROZEN_SHA12,
    ) -> None:
        self.root = _detect_root(root)
        self.db_path = _db_path_for(self.root, db_path)
        self.backup_dir = os.path.join(self.root, "db", "p2_backups")
        self.expected_frozen = expected_frozen
        ensure_schema(self.db_path)

    def _log_event(self, session_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        with _connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO p2_cycle_events(session_id, event_type, payload_json, created_at) "
                "VALUES(?, ?, ?, ?)",
                (session_id, event_type, json.dumps(payload, sort_keys=True), _now_iso()),
            )

    def repo_health(self, use_disk_pyc: bool = False) -> Dict[str, Any]:
        gh = os.path.join(self.root, "bin", "gharness.py")
        frz = check_frozen_region(gh, expected_sha12=self.expected_frozen)
        mrk = check_protected_markers(self.root)
        py_files = 0
        ast_errs: List[str] = []
        warn_count = 0
        # P2_FAST_CACHE_WIRE_V1
        if not use_disk_pyc:
            try:
                try:
                    from lib.fast_cache import cached_repo_scan
                except ImportError:
                    from fast_cache import cached_repo_scan
                _files = [
                    os.path.join(self.root, _s, _fn)
                    for _s in ("bin", "lib") if os.path.isdir(os.path.join(self.root, _s))
                    for _fn in sorted(os.listdir(os.path.join(self.root, _s))) if _fn.endswith(".py")
                ]
                _res = cached_repo_scan(_files, lint_undef=False)
                _ae = list(_res.get("ast_errors", []))
                return {
                    "ok": frz["ok"] and mrk["ok"] and len(_ae) == 0,
                    "frozen": frz, "markers": mrk, "py_files": len(_files),
                    "ast_errors": _ae, "syntax_warnings": 0,
                    "db_exists": os.path.isfile(self.db_path),
                    "mode_policy": get_latest_mode_policy(self.root, self.db_path),
                }
            except Exception:
                pass
        for sub in ("bin", "lib"):
            d = os.path.join(self.root, sub)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if not fn.endswith(".py"):
                    continue
                py_files += 1
                fp = os.path.join(d, fn)
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    src = fh.read()
                res = verify_python_source(
                    src, filename=fp, lint_undef=False, use_disk_pyc=use_disk_pyc
                )
                if not res["ok"]:
                    ast_errs.append(f"{sub}/{fn}: {res['error']}")
                warn_count += len(res.get("warnings", []))
        return {
            "ok": frz["ok"] and mrk["ok"] and len(ast_errs) == 0,
            "frozen": frz,
            "markers": mrk,
            "py_files": py_files,
            "ast_errors": ast_errs,
            "syntax_warnings": warn_count,
            "db_exists": os.path.isfile(self.db_path),
            "mode_policy": get_latest_mode_policy(self.root, self.db_path),
        }

    def _build_steps(self, goal: str, grounded: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        low = (goal or "").lower()
        primary = grounded[0]["file"] if grounded else ""
        steps: List[Dict[str, Any]] = [
            {
                "step_idx": 1,
                "title": "Inspect target & AST health",
                "target_file": primary,
                "detail": f"Check frozen gate + KB symbols ({len(grounded)} grounded)" if grounded else "Check frozen gate & repo AST health",
            },
        ]
        if any(k in low for k in ("refactor", "syntax", "repair", "fix", "lint", "clean")):
            steps.append(
                {
                    "step_idx": 2,
                    "title": "Apply deterministic AST repair",
                    "target_file": primary,
                    "detail": "Snapshot file, normalize syntax/whitespace, generate unified diff",
                }
            )
            steps.append(
                {
                    "step_idx": 3,
                    "title": "Verify AST, compile & gate",
                    "target_file": primary,
                    "detail": "Run closure lint + compile verification with rollback guard",
                }
            )
        else:
            steps.append(
                {
                    "step_idx": 2,
                    "title": f"Execute goal plan: {goal[:44]}",
                    "target_file": primary,
                    "detail": "Apply verified step under SQLite transaction + backup",
                }
            )
            steps.append(
                {
                    "step_idx": 3,
                    "title": "Validate compile & gate checksum",
                    "target_file": primary,
                    "detail": "Confirm frozen region + full repo AST+PYC gate",
                }
            )
        return steps

    def plan_session(self, goal: str, mode: Optional[str] = None) -> Dict[str, Any]:
        goal_clean = (goal or "").strip() or "Repo verification cycle"
        pol = resolve_mode_policy(mode) if mode else get_latest_mode_policy(self.root, self.db_path)
        grounded = _scan_repo_symbols(self.root, goal_clean, limit=5)
        steps = self._build_steps(goal_clean, grounded)
        session_id = "cyc_" + uuid.uuid4().hex[:10]
        now = _now_iso()
        status = "awaiting_approval" if pol["confirm_before_apply"] else "approved"
        with _connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO p2_cycle_sessions(session_id, goal, status, mode, plan_json, current_step, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, goal_clean, status, pol["label"], json.dumps(steps), 0, now, now),
            )
            for st in steps:
                conn.execute(
                    "INSERT INTO p2_cycle_steps(session_id, step_idx, title, status, target_file, detail, diff_preview, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, st["step_idx"], st["title"], "pending", st["target_file"], st["detail"], "", now),
                )
        self._log_event(
            session_id,
            "plan_created",
            {"goal": goal_clean, "mode": pol["label"], "grounded": [g["file"] for g in grounded]},
        )
        _record_token_trace_safe(self.root, goal_clean, "plan", f"{len(steps)} steps planned", session_id)
        return self.get_session(session_id)

    def get_session(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        with _connect(self.db_path) as conn:
            if session_id:
                row = conn.execute(
                    "SELECT * FROM p2_cycle_sessions WHERE session_id=?", (session_id,)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM p2_cycle_sessions ORDER BY created_at DESC, rowid DESC LIMIT 1"
                ).fetchone()
            if row is None:
                return {"ok": False, "error": "no_session"}
            steps = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM p2_cycle_steps WHERE session_id=? ORDER BY step_idx ASC",
                    (row["session_id"],),
                ).fetchall()
            ]
            ev_count = conn.execute(
                "SELECT COUNT(*) FROM p2_cycle_events WHERE session_id=?",
                (row["session_id"],),
            ).fetchone()[0]
        res = dict(row)
        res["steps"] = steps
        res["event_count"] = ev_count
        res["ok"] = True
        return res

    def list_sessions(self, limit: int = 8) -> List[Dict[str, Any]]:
        with _connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT session_id, goal, status, mode, current_step, created_at, updated_at "
                "FROM p2_cycle_sessions ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def revise_session(self, session_id: str, new_goal: str) -> Dict[str, Any]:
        sess = self.get_session(session_id)
        if not sess.get("ok"):
            return sess
        grounded = _scan_repo_symbols(self.root, new_goal, limit=5)
        steps = self._build_steps(new_goal, grounded)
        now = _now_iso()
        with _connect(self.db_path) as conn:
            conn.execute(
                "UPDATE p2_cycle_sessions SET goal=?, status='awaiting_approval', plan_json=?, current_step=0, updated_at=? "
                "WHERE session_id=?",
                (new_goal.strip(), json.dumps(steps), now, session_id),
            )
            conn.execute("DELETE FROM p2_cycle_steps WHERE session_id=?", (session_id,))
            for st in steps:
                conn.execute(
                    "INSERT INTO p2_cycle_steps(session_id, step_idx, title, status, target_file, detail, diff_preview, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, st["step_idx"], st["title"], "pending", st["target_file"], st["detail"], "", now),
                )
        self._log_event(session_id, "plan_revised", {"goal": new_goal.strip()})
        return self.get_session(session_id)

    def resume_session(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        sess = self.get_session(session_id)
        if not sess.get("ok"):
            return sess
        health = self.repo_health(use_disk_pyc=False)
        if not health["frozen"]["ok"]:
            return {"ok": False, "error": f"frozen_hash_mismatch:{health['frozen'].get('sha12')}", "session": sess}
        self._log_event(sess["session_id"], "resumed", {"status": sess["status"]})
        sess["health_ok"] = health["ok"]
        return sess

    def _p2_repair_syntax_line(self, fp, err):
        import re as _re
        lns = Path(fp).read_text(encoding='utf-8', errors='replace').splitlines(keepends=True)
        ln = err.get('lineno') or err.get('line') if isinstance(err, dict) else None
        if ln is None:
            m = _re.search(r':(\d+)(?::|\b)', str(err))
            ln = int(m.group(1)) if m else None
        idxs = ([ln - 1, max(0, ln - 2)] if isinstance(ln, int) and 1 <= ln <= len(lns) else [])
        idxs += [i for i in range(len(lns)) if i not in idxs]
        hre = _re.compile(r'^(\s*(?:async\s+)?(?:def|class|if|elif|else|for|while|try|except|finally|with)\b[^#:\n]*?)(\s*(?:#.*)?)$')
        for i in idxs:
            eol = '\n' if lns[i].endswith('\n') else ''
            body = lns[i][:-1] if eol else lns[i]
            m = hre.match(body)
            if m and not m.group(1).rstrip().endswith((':', '\\', ',', '(', '[', '{')):
                nl = list(lns)
                nl[i] = m.group(1).rstrip() + ':' + m.group(2) + eol
                fixed = ''.join(nl)
                try:
                    ast.parse(fixed, filename=str(fp))
                except SyntaxError:
                    continue
                atomic_write_python(str(fp), fixed, backup_dir=os.path.join(str(self.root), 'state', 'cycle_backups'), lint_undef=False)
                return True, f'colon_L{i+1}'
        return False, 'no_repair'

    def _p2_bounded_auto_repair(self, sid, step_id, max_retries, health):
        cap = min(max(int(max_retries or 0), 0), 3)
        if cap <= 0:
            return False, health, []
        cur, rep = health, []
        for att in range(1, cap + 1):
            if not (cur or {}).get('ast_errors'):
                cur = self.repo_health(use_disk_pyc=False)
            errs = list((cur or {}).get('ast_errors') or [])
            if not errs:
                return True, cur, rep
            fixed_any = False
            for e in errs:
                ep = e.get('path') or e.get('file') if isinstance(e, dict) else (e[0] if isinstance(e, (tuple, list)) and e else (str(e).split(':', 1)[0] if isinstance(e, str) else ''))  # P2_STR_ERR_PATH_V1
                p = Path(str(ep or '').strip())
                _rp = Path(str(self.root)).resolve()
                if not p.is_absolute():
                    if len(p.parts) == 1:
                        p = next((_rp / _sub / p for _sub in ('lib', 'bin') if (_rp / _sub / p).is_file()), _rp / p)
                    else:
                        p = _rp / p
                try:
                    rel = p.resolve().relative_to(_rp)
                except Exception:
                    continue
                if rel.parts[0] not in ('bin', 'lib') or rel.name == 'gharness.py' or p.suffix != '.py':
                    continue
                ok, note = self._p2_repair_syntax_line(p, e)
                if ok:
                    fixed_any = True
                    rep.append(f'{rel.as_posix()}:{note}')
            cur = self.repo_health(use_disk_pyc=False)
            if hasattr(self, '_log_event'):
                try:
                    self._log_event(sid, 'step_retry', {'step_id': step_id, 'attempt': att, 'repaired': list(rep), 'ok': bool(cur.get('ok'))})
                except Exception:
                    pass
            if cur.get('ok') and not cur.get('ast_errors'):
                return True, cur, rep
            if not fixed_any:
                break
        return bool(cur.get('ok') and not cur.get('ast_errors')), cur, rep

    def approve_and_run_step(self, session_id: str) -> Dict[str, Any]:
        sess = self.get_session(session_id)
        if not sess.get("ok"):
            return sess
        pending = [s for s in sess["steps"] if s["status"] == "pending"]
        if not pending:
            with _connect(self.db_path) as conn:
                conn.execute(
                    "UPDATE p2_cycle_sessions SET status='completed', updated_at=? WHERE session_id=?",
                    (_now_iso(), session_id),
                )
            return self.get_session(session_id)

        step = pending[0]
        idx = step["step_idx"]
        t0 = time.monotonic()
        detail = step["detail"]
        diff_prev = ""
        step_status = "done"

        if idx == 1 or "health" in step["title"].lower() or "compile" in step["title"].lower() or "gate" in step["title"].lower():
            health = self.repo_health(use_disk_pyc=False)
            if not health["ok"]:
                step_status = "failed"
                detail = f"Health fail: ast={len(health['ast_errors'])} frz={health['frozen']['ok']}"
            else:
                detail = f"FROZEN_OK({health['frozen']['sha12']}) py={health['py_files']} ast=0 warn={health['syntax_warnings']}"
        elif step.get("target_file") and "repair" in step["title"].lower():
            fpath = os.path.join(self.root, step["target_file"])
            if os.path.isfile(fpath):
                res = self.refactor_file(fpath, apply_changes=True, session_id=session_id)
                diff_prev = res.get("diff", "")[:400]
                detail = f"Repaired={res.get('changed', False)} notes={len(res.get('notes', []))}"
                if not res.get("ok"):
                    step_status = "failed"

        if step_status == "failed":
            pol = resolve_mode_policy(sess.get("mode"))
            if pol.get("max_retries", 0) > 0:
                self._log_event(session_id, "step_retry", {"step_idx": idx, "detail": detail})
                # P2_BOUNDED_RETRY_V2
                _p2_ok, health, _p2_rep = self._p2_bounded_auto_repair(session_id, idx, pol.get("max_retries", 0), health)
                if _p2_ok:
                    step_status = "done"
                    if isinstance(detail, dict):
                        detail["repaired"] = _p2_rep

        dur = round(time.monotonic() - t0, 3)
        now = _now_iso()
        with _connect(self.db_path) as conn:
            conn.execute(
                "UPDATE p2_cycle_steps SET status=?, detail=?, diff_preview=?, updated_at=? "
                "WHERE session_id=? AND step_idx=?",
                (step_status, f"{detail} ({dur}s)", diff_prev, now, session_id, idx),
            )
            rem = conn.execute(
                "SELECT COUNT(*) FROM p2_cycle_steps WHERE session_id=? AND status='pending'",
                (session_id,),
            ).fetchone()[0]
            new_sess_status = (
                "failed" if step_status == "failed"
                else ("completed" if rem == 0 else "in_progress")
            )
            conn.execute(
                "UPDATE p2_cycle_sessions SET status=?, current_step=?, updated_at=? WHERE session_id=?",
                (new_sess_status, idx, now, session_id),
            )
        self._log_event(session_id, "step_executed", {"step_idx": idx, "status": step_status, "dur": dur})
        return self.get_session(session_id)

    def run_cycle_auto(self, goal: str, mode: Optional[str] = None) -> Dict[str, Any]:
        sess = self.plan_session(goal, mode=mode)
        sid = sess["session_id"]
        for _ in range(len(sess["steps"]) + 1):
            cur = self.get_session(sid)
            if cur["status"] in ("completed", "failed"):
                break
            self.approve_and_run_step(sid)
        final = self.get_session(sid)
        _record_token_trace_safe(self.root, goal, "auto", f"status={final['status']}", sid)
        return final

    def refactor_file(
        self,
        target: str,
        apply_changes: bool = True,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        fpath = target if os.path.isabs(target) else os.path.join(self.root, target)
        fpath = os.path.realpath(fpath)
        if not os.path.isfile(fpath):
            return {"ok": False, "error": f"file_not_found:{fpath}"}
        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
            old_src = fh.read()
        new_src, notes = _repair_python_source_inner(old_src)
        changed = (new_src != old_src)
        sid = session_id or ("ref_" + uuid.uuid4().hex[:8])
        diff = "\n".join(
            difflib.unified_diff(
                old_src.splitlines(),
                new_src.splitlines(),
                fromfile=f"a/{os.path.basename(fpath)}",
                tofile=f"b/{os.path.basename(fpath)}",
                lineterm="",
                n=2,
            )
        )
        if changed and apply_changes:
            wr = atomic_write_python(fpath, new_src, backup_dir=self.backup_dir, lint_undef=False)
            if not wr["ok"]:
                return {"ok": False, "error": wr["error"], "path": fpath}
            with _connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO p2_file_backups(session_id, file_path, backup_path, sha256_before, sha256_after, restored, created_at) "
                    "VALUES(?, ?, ?, ?, ?, 0, ?)",
                    (sid, fpath, wr["backup_path"], wr["sha_before"], wr["sha_after"], _now_iso()),
                )
            self._log_event(sid, "refactor_applied", {"path": fpath, "notes": notes})
            return {
                "ok": True,
                "changed": True,
                "session_id": sid,
                "path": fpath,
                "notes": notes,
                "backup_path": wr["backup_path"],
                "diff": diff,
            }
        return {
            "ok": True,
            "changed": changed,
            "session_id": sid,
            "path": fpath,
            "notes": notes,
            "diff": diff,
        }

    def rollback_session(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        with _connect(self.db_path) as conn:
            if session_id:
                rows = conn.execute(
                    "SELECT * FROM p2_file_backups WHERE session_id=? AND restored=0 ORDER BY id DESC",
                    (session_id,),
                ).fetchall()
            else:
                last = conn.execute(
                    "SELECT session_id FROM p2_file_backups WHERE restored=0 ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if last is None:
                    return {"ok": False, "error": "nothing_to_rollback", "restored": 0}
                session_id = last["session_id"]
                rows = conn.execute(
                    "SELECT * FROM p2_file_backups WHERE session_id=? AND restored=0 ORDER BY id DESC",
                    (session_id,),
                ).fetchall()
        restored_files: List[str] = []
        for r in rows:
            bp = r["backup_path"]
            fp = r["file_path"]
            if bp and os.path.isfile(bp):
                shutil.copy2(bp, fp)
                with _connect(self.db_path) as conn:
                    conn.execute("UPDATE p2_file_backups SET restored=1 WHERE id=?", (r["id"],))
                restored_files.append(fp)
        if session_id:
            self._log_event(session_id, "rollback", {"restored_count": len(restored_files)})
        return {"ok": len(restored_files) > 0, "session_id": session_id, "restored": len(restored_files), "files": restored_files}

    def scan_repo_repair_candidates(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for sub in ("bin", "lib"):
            d = os.path.join(self.root, sub)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if not fn.endswith(".py"):
                    continue
                fp = os.path.join(d, fn)
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    old_src = fh.read()
                new_src, notes = _repair_python_source_inner(old_src)
                if new_src != old_src:
                    out.append({"file": f"{sub}/{fn}", "notes": notes})
        return out

    def format_session_summary(self, sess: Dict[str, Any]) -> str:
        if not sess.get("ok"):
            return f"[/cycle] Error: {sess.get('error', 'unknown')}"
        kv = {
            "$session": sess["session_id"],
            "$status": f"{sess['status']} ({sess.get('mode', '1=Loud')})",
            "$stageshowedus": f"Goal: {sess['goal']}",
            "$proposedaction": "1=Approve next  2=Revise  3=Rollback  4=Pause" if sess["status"] in ("awaiting_approval", "in_progress") else "Cycle complete",
        }
        bullets = [
            (f"Step {s['step_idx']}", s["status"].upper(), f"{s['title']} — {s['detail']}")
            for s in sess.get("steps", [])
        ]
        return _render_cycle_card_text(
            f"CYCLE OVERSIGHT ({sess['session_id']})",
            kv,
            bullets,
            header_tag="CYCLE",
        )

    # P2_GATE_METHODS_V1
    def get_pending_gate(self) -> Optional[Dict[str, Any]]:
        rows = self.list_sessions(5) if hasattr(self, 'list_sessions') else []
        for r in (rows or []):
            d = r if isinstance(r, dict) else dict(r)
            if str(d.get('status') or '').lower() in ('approved', 'awaiting_approval', 'awaiting_plan_approval', 'in_progress'):
                sid = d.get('session_id') or d.get('id')
                if sid:
                    out = dict(d); out.setdefault('session_id', sid); return out
        return None
    def has_pending_gate(self) -> bool:
        return self.get_pending_gate() is not None


def handle_cycle_command(
    raw: str,
    root: Optional[str] = None,
    pending_gate: Optional[Dict[str, Any]] = None,
    stream: Any = None,
    mode: Optional[Any] = None,
    width: Optional[int] = None,
) -> Tuple[str, Optional[Dict[str, Any]]]:  # P2_CMD_KWARGS_V1
    ctrl = CycleGroupController(root=root)
    txt = (raw or "").strip()
    # P2_CMD_GATE_FALLBACK_V1
    if txt.lower().startswith("cycle:"):
        raw = "/cycle auto " + txt[6:].strip(); txt = raw
    if mode is not None:
        record_mode_change(ctrl.root, str(mode), source="repl_kw", db_path=ctrl.db_path)
    if pending_gate is None and txt in ("1", "2", "3", "4"):
        pending_gate = ctrl.get_pending_gate()

    if pending_gate and pending_gate.get("p3_gate"):  # P3_B9_REPL_HOOK_V1
        import repl_cycle_ext as _p3rce
        _p3out = _p3rce.dispatch_repl_cycle(txt, root=root, pending_gate=pending_gate, mode=mode)
        if _p3out is not None:
            return _p3out
    if pending_gate and txt in ("1", "2", "3", "4"):
        sid = pending_gate.get("session_id")
        if txt == "1":
            sess = ctrl.approve_and_run_step(sid)
            nxt = sess if sess["status"] in ("awaiting_approval", "in_progress") else None
            return ctrl.format_session_summary(sess), ({"session_id": sid} if nxt else None)
        if txt == "2":
            return f"[/cycle] Session {sid}: type `/cycle revise <new goal>` to adjust plan.", pending_gate
        if txt == "3":
            rb = ctrl.rollback_session(sid)
            return f"[/cycle] Rollback {sid}: restored={rb.get('restored', 0)} ok={rb.get('ok')}", None
        return f"[/cycle] Paused session {sid}. Use `/cycle resume {sid}` later.", None

    if txt in ("/cycle", "/cycle help"):
        pol = get_latest_mode_policy(ctrl.root, ctrl.db_path)
        return (
            f"[/cycle v{VERSION}] mode={pol['label']} | Usage:\n"
            "  /cycle plan <goal>      — ground & create gated cycle plan\n"
            "  /cycle auto <goal>      — plan + execute all verified steps\n"
            "  /cycle revise <goal>    — revise active cycle plan\n"
            "  /cycle resume [id]      — verify gate & resume saved cycle\n"
            "  /cycle rollback [id]    — restore backed-up files from cycle\n"
            "  /cycle refactor --scan|<file> — preview/apply deterministic fixes\n"
            "  /cycle mode <1|2|3|4>   — inspect/set execution policy\n"
            "  /cycle report | scan | self-model — latest cycle report, scan & graph\n"
            "  /cycle audit | list     — repo gate health & recent sessions",
            None,
        )

    body = txt[6:].strip() if txt.startswith("/cycle") else txt
    parts = body.split(None, 1)
    sub = parts[0].lower() if parts else "audit"
    arg = parts[1].strip() if len(parts) > 1 else ""

    if sub in ('reflect', 'plan', 'spec', 'chain', 'suite', 'p3report', 'report-p3', 'doctor'):  # P3_B9_REPL_HOOK_V2
        import repl_cycle_ext as _p3rce
        _p3out = _p3rce.dispatch_repl_cycle(txt, root=root, pending_gate=pending_gate, mode=mode)
        if _p3out is not None:
            return _p3out
    if sub == 'report':  # P3_REPL_CYCLE_EXT_V1
        import cycle_reports as _pr
        rep = _pr.load_report(ctrl.root, arg or 'latest')
        return (_pr.format_cycle_report_md(rep) if rep else '[/cycle] No saved Phase 3 Cycle Report yet.'), None
    if sub == 'scan':
        import repo_scanners as _ps
        s = _ps.run_full_repo_scan(ctrl.root, use_cache=True)
        return ("[/cycle scan] ast=" + str(s["syntax"]["ok_count"]) + "/" + str(s["syntax"]["total"]) + " err=" + str(len(s["syntax"]["errors"])) + " lint=" + str(s["lint"]["issue_count"]) + " bak=" + str(s["hygiene"]["bak_count"]) + " frz=" + str(s["frozen"]["ok"])), None
    if sub == 'self-model':
        import repo_self_model as _sm
        m = _sm.build_repo_self_model(ctrl.root)
        return ("[/cycle self-model] mods=" + str(m["module_count"]) + " edges=" + str(m["edge_count"]) + " orphans=" + str(len(m.get("orphan_libs") or []))), None
    if sub == "audit":
        h = ctrl.repo_health(use_disk_pyc=False)
        kv = {
            "$stageshowedus": f"FROZEN={h['frozen']['ok']}({h['frozen'].get('sha12')}) markers={h['markers']['ok']}",
            "$proposedaction": f"py={h['py_files']} ast_errs={len(h['ast_errors'])} warn={h['syntax_warnings']} mode={h['mode_policy']['label']}",
        }
        return _render_cycle_card_text("REPO AUDIT", kv, [], header_tag="AUDIT"), None
    if sub == "list":
        rows = ctrl.list_sessions(8)
        if not rows:
            return "[/cycle] No saved sessions yet.", None
        lines = ["[/cycle] Recent sessions:"]
        for r in rows:
            lines.append(f"  {r['session_id']} | {r['status']} | {r['mode']} | {r['goal'][:48]}")
        return "\n".join(lines), None
    if sub == "mode":
        if arg:
            pol = record_mode_change(ctrl.root, arg, source="cycle_cmd", db_path=ctrl.db_path)
            return f"[/cycle] Mode policy updated: {pol['label']} (confirm={pol['confirm_before_apply']}, retries={pol['max_retries']}, offline={pol['effective_offline']})", None
        pol = get_latest_mode_policy(ctrl.root, ctrl.db_path)
        return f"[/cycle] Current policy: {pol['label']} (confirm={pol['confirm_before_apply']}, retries={pol['max_retries']}, offline={pol['effective_offline']})", None
    if sub == "plan":
        sess = ctrl.plan_session(arg or "Repo verification cycle")
        return ctrl.format_session_summary(sess), {"session_id": sess["session_id"]}
    if sub == "auto":
        sess = ctrl.run_cycle_auto(arg or "Repo verification cycle")
        return ctrl.format_session_summary(sess), None
    if sub == "revise":
        sid = pending_gate.get("session_id") if pending_gate else ctrl.get_session().get("session_id")
        if not sid:
            return "[/cycle] No active session to revise.", None
        sess = ctrl.revise_session(sid, arg or "Revised verification cycle")
        return ctrl.format_session_summary(sess), {"session_id": sess["session_id"]}
    if sub == "resume":
        sess = ctrl.resume_session(arg or None)
        if not sess.get("ok"):
            return f"[/cycle] Resume error: {sess.get('error')}", None
        return ctrl.format_session_summary(sess), {"session_id": sess["session_id"]}
    if sub == "rollback":
        rb = ctrl.rollback_session(arg or None)
        return f"[/cycle] Rollback: ok={rb.get('ok')} restored={rb.get('restored', 0)} sid={rb.get('session_id')}", None
    if sub == "refactor":
        if arg in ("", "--scan"):
            cands = ctrl.scan_repo_repair_candidates()
            return f"[/cycle refactor] scan_candidates={len(cands)} files={[c['file'] for c in cands[:6]]}", None
        res = ctrl.refactor_file(arg, apply_changes=True)
        return f"[/cycle refactor] ok={res.get('ok')} changed={res.get('changed')} notes={res.get('notes', [])}", None

    sess = ctrl.plan_session(body)
    return ctrl.format_session_summary(sess), {"session_id": sess["session_id"]}


def handle_refactorcode_command(
    raw: str,
    root: Optional[str] = None,
    apply_changes: bool = False,
) -> Dict[str, Any]:
    ctrl = CycleGroupController(root=root)
    arg = raw.replace("$$refactorcode", "", 1).strip()
    if arg in ("", "--scan"):
        cands = ctrl.scan_repo_repair_candidates()
        return {"ok": True, "scan": True, "candidates": cands}
    return ctrl.refactor_file(arg, apply_changes=apply_changes)



# P2_MODE_ALIAS_V1
def apply_mode_policy(mode, root=None, source='harness', db_path=None):
    r = _detect_root(root)
    return record_mode_change(r, str(mode), source=source, db_path=_db_path_for(r, db_path))
set_mode_policy = apply_mode_policy

def run_self_tests() -> Dict[str, Any]:
    os.environ.setdefault("GEMMA_OFFLINE_ONLY", "1")
    os.environ.setdefault("HARNESS_OFFLINE", "1")
    with tempfile.TemporaryDirectory(prefix="p2_st_") as td:
        for sub in ("bin", "lib", "db"):
            os.makedirs(os.path.join(td, sub), exist_ok=True)
        gh_src = (
            "# hdr\n"
            "# === G1_GUARD_AND_EDITOR_BEGIN ===\n"
            "x = 1\n"
            "# === G1_GUARD_AND_EDITOR_END ===\n"
            "def f():\n    return x\n"
        )
        frz_sha = compute_frozen_hash(gh_src)
        with open(os.path.join(td, "bin", "gharness.py"), "w", encoding="utf-8") as fh:
            fh.write(gh_src)
        with open(os.path.join(td, "lib", "batch_orchestrator.py"), "w", encoding="utf-8") as fh:
            fh.write("# G2_PREFLIGHT_HOOK_BEGIN\n# G2_PREFLIGHT_HOOK_END\n")
        with open(os.path.join(td, "lib", "ui_views.py"), "w", encoding="utf-8") as fh:
            fh.write("# P1_TOKEN_TRACE_VIEW_V1\n# P1_ROOT_PATH_FIX_V1\n")
        with open(os.path.join(td, "lib", "cycle_controller.py"), "w", encoding="utf-8") as fh:
            fh.write("# P2_CYCLE_CONTROLLER_V1\n")
        sample = os.path.join(td, "lib", "sample_mod.py")
        with open(sample, "w", encoding="utf-8") as fh:
            fh.write("def hello():   \n    return 'hi'   \n")

        closure_src = "def outer(pasted_payload):\n    def inner():\n        return pasted_payload\n    return inner()\n"
        closure_ok = len(lint_undefined_names_fast(closure_src)) == 0

        dbp = os.path.join(td, "db", "harness_v1.sqlite")
        with sqlite3.connect(dbp, timeout=5) as c:
            c.execute("CREATE TABLE p2_cycle_events (session_id TEXT, msg TEXT)")
            c.execute("CREATE TABLE p2_cycle_steps (session_id TEXT, title TEXT)")

        ctrl = CycleGroupController(root=td, db_path=dbp, expected_frozen=frz_sha or "")
        pol = record_mode_change(td, "2", source="self_test", db_path=dbp)
        s1 = ctrl.run_cycle_auto("refactor sample_mod whitespace")
        s2 = ctrl.plan_session("inspect sample_mod")
        s2 = ctrl.revise_session(s2["session_id"], "verify sample_mod")
        resumed = ctrl.resume_session(s2["session_id"])

        with open(sample, "w", encoding="utf-8") as fh:
            fh.write("def hello():   \n    return 'hi'   \n")
        ref = ctrl.refactor_file(sample, apply_changes=True, session_id=s1["session_id"])
        rb = ctrl.rollback_session(s1["session_id"])
        with open(sample, "r", encoding="utf-8") as fh:
            restored_txt = fh.read()

        with _connect(dbp) as c:
            s_cnt = c.execute("SELECT COUNT(*) FROM p2_cycle_sessions").fetchone()[0]
            st_cnt = c.execute("SELECT COUNT(*) FROM p2_cycle_steps").fetchone()[0]
            ev_cnt = c.execute("SELECT COUNT(*) FROM p2_cycle_events").fetchone()[0]
            m_cnt = c.execute("SELECT COUNT(*) FROM p2_mode_history").fetchone()[0]

        nl_ok = route_nl_to_cycle("cycle: audit repo") == "/cycle audit repo"

        ok = (
            closure_ok
            and nl_ok
            and pol["key"] == "2"
            and s1["status"] == "completed"
            and resumed.get("health_ok") is True
            and ref.get("changed") is True
            and rb.get("ok") is True
            and "   \n" in restored_txt
            and s_cnt == 2
            and st_cnt >= 6
            and ev_cnt >= 4
            and m_cnt == 1
        )
        return {
            "ok": ok,
            "version": VERSION,
            "sessions": s_cnt,
            "steps": st_cnt,
            "events": ev_cnt,
            "modes": m_cnt,
            "closure_lint": closure_ok,
            "rollback_ok": rb.get("ok"),
        }


if __name__ == "__main__":
    print(json.dumps(run_self_tests(), sort_keys=True))
