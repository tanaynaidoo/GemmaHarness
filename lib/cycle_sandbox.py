from __future__ import annotations
import ast, json, os, py_compile, sqlite3, subprocess, sys, tempfile, warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_HARNESS_ROOT = Path(__file__).resolve().parent.parent
if not (_HARNESS_ROOT / "lib").exists():
    _HARNESS_ROOT = Path(os.environ.get("GHARNESS_HOME") or Path(__file__).resolve().parent.parent)
for _p in (str(_HARNESS_ROOT / "lib"), str(_HARNESS_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
_DEFAULT_DB = _HARNESS_ROOT / "db" / "harness_v1.sqlite"

try:
    from lib.batch_guardrails import atomic_write_py as _atomic_write_py
except Exception:
    try:
        from batch_guardrails import atomic_write_py as _atomic_write_py
    except Exception:
        _atomic_write_py = None

try:
    from lib.batch_crash_shield import build_clean_subprocess_env as _build_env, protected_markers_intact as _marks_ok
except Exception:
    try:
        from batch_crash_shield import build_clean_subprocess_env as _build_env, protected_markers_intact as _marks_ok
    except Exception:
        _build_env, _marks_ok = None, None

_DDL = (
    "CREATE TABLE IF NOT EXISTS cycle_sandbox_runs("
    "id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT NOT NULL,cycle_name TEXT NOT NULL,"
    "target_path TEXT NOT NULL,status TEXT NOT NULL,refracted INTEGER NOT NULL DEFAULT 0,"
    "promoted INTEGER NOT NULL DEFAULT 0,refract_notes TEXT NOT NULL DEFAULT '',"
    "error_summary TEXT NOT NULL DEFAULT '');"
    "CREATE INDEX IF NOT EXISTS idx_csr_ts ON cycle_sandbox_runs(ts);"
)

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def ensure_cycle_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_DDL)
    conn.commit()

def _sub_env() -> dict[str, str]:
    if _build_env is not None:
        return _build_env(harness_root=_HARNESS_ROOT, offline=True)
    env = os.environ.copy()
    parts = [str(_HARNESS_ROOT), str(_HARNESS_ROOT / "lib")]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["GEMMA_OFFLINE_ONLY"] = "1"
    env["HARNESS_OFFLINE"] = "1"
    env["PYTHONWARNINGS"] = "error::SyntaxWarning"
    return env

def _verify_src(src: str, fn: str = "<sb>") -> tuple[bool, str]:
    if "\ufffd" in src or "\x00" in src:
        return False, "forbidden_char"
    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)
        warnings.simplefilter("error", DeprecationWarning)
        try:
            ast.parse(src, filename=fn)
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"
    return True, "OK"

def auto_refract_source(source: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    norm = source.replace("\r\n", "\n").replace("\r", "\n")
    if norm != source:
        notes.append("normalized_crlf")
    ok, _ = _verify_src(norm)
    if not ok:
        return norm, notes
    tree = ast.parse(norm)
    imp, used, assg = set(), set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imp.update(a.asname or a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            imp.update(a.asname or a.name for a in n.names)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            assg.add(n.name)
        elif isinstance(n, ast.Name):
            (assg if isinstance(n.ctx, ast.Store) else used).add(n.id)
        elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
            used.add(n.value.id)
    miss = [m for m in ("re", "os", "sys", "json") if m in used and m not in imp and m not in assg]
    if miss:
        lines = norm.splitlines(keepends=True)
        idx = 0
        while idx < len(lines) and (lines[idx].startswith("#") or "from __future__" in lines[idx]):
            idx += 1
        lines.insert(idx, "".join(f"import {m}\n" for m in miss))
        norm = "".join(lines)
        notes.append("added_imports:" + ",".join(miss))
    return norm, notes

def _log(dbp: Path, cyc: str, tgt: str, st: str, ref: bool, prom: bool, notes: list[str], err: str) -> None:
    try:
        dbp.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(str(dbp), timeout=5.0)
        try:
            ensure_cycle_schema(c)
            c.execute("INSERT INTO cycle_sandbox_runs(ts,cycle_name,target_path,status,refracted,promoted,refract_notes,error_summary) VALUES(?,?,?,?,?,?,?,?)", (_now(), cyc[:80], tgt[:240], st[:32], int(ref), int(prom), json.dumps(notes), err[:500]))
            c.commit()
        finally:
            c.close()
    except Exception:
        pass

def run_sandbox_cycle(target_path: str | Path, candidate_source: str, *, db_path: str | Path | None = None, cycle_name: str = "p1_cycle", promote: bool = False, dry_run_cmd: list[str] | None = None, required_markers: list[str] | None = None) -> dict[str, Any]:
    tgt = Path(target_path)
    dbp = Path(db_path) if db_path is not None else _DEFAULT_DB
    ref_src, notes = auto_refract_source(candidate_source)
    was_ref = bool(notes)
    ok, err = _verify_src(ref_src, str(tgt))
    if not ok:
        _log(dbp, cycle_name, str(tgt), "REJECTED_SYNTAX", was_ref, False, notes, err)
        return {"ok": False, "status": "REJECTED_SYNTAX", "refracted": was_ref, "promoted": False, "refract_notes": notes, "error": err}
    if _marks_ok is not None:
        m_ok, miss = _marks_ok(tgt, ref_src, required_markers=required_markers)
        if not m_ok:
            msg = f"missing_markers:{','.join(miss)}"
            _log(dbp, cycle_name, str(tgt), "REJECTED_MARKERS", was_ref, False, notes, msg)
            return {"ok": False, "status": "REJECTED_MARKERS", "refracted": was_ref, "promoted": False, "refract_notes": notes, "error": msg}
    with tempfile.TemporaryDirectory(prefix="p1_sb_") as td:
        sf = Path(td) / tgt.name
        sf.write_text(ref_src, encoding="utf-8")
        try:
            py_compile.compile(str(sf), doraise=True)
        except Exception as exc:
            _log(dbp, cycle_name, str(tgt), "REJECTED_COMPILE", was_ref, False, notes, str(exc))
            return {"ok": False, "status": "REJECTED_COMPILE", "refracted": was_ref, "promoted": False, "refract_notes": notes, "error": str(exc)}
        cmd = dry_run_cmd or [sys.executable, "-W", "error::SyntaxWarning", "-m", "py_compile", str(sf)]
        proc = subprocess.run(cmd, cwd=td, env=_sub_env(), capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout or f"rc={proc.returncode}").strip()
            _log(dbp, cycle_name, str(tgt), "REJECTED_SUBPROC", was_ref, False, notes, msg)
            return {"ok": False, "status": "REJECTED_SUBPROC", "refracted": was_ref, "promoted": False, "refract_notes": notes, "error": msg}
    prom = False
    if promote:
        if _atomic_write_py is not None:
            res = _atomic_write_py(str(tgt), ref_src)
            p_ok = bool(res[0]) if isinstance(res, tuple) else bool(res.get("ok", True)) if isinstance(res, dict) else True
            if not p_ok:
                _log(dbp, cycle_name, str(tgt), "PROMOTE_FAILED", was_ref, False, notes, str(res))
                return {"ok": False, "status": "PROMOTE_FAILED", "refracted": was_ref, "promoted": False, "refract_notes": notes, "error": str(res)}
        else:
            tgt.parent.mkdir(parents=True, exist_ok=True)
            tmp = tgt.with_name(tgt.name + ".tmp_prom")
            tmp.write_text(ref_src, encoding="utf-8")
            os.replace(str(tmp), str(tgt))
        prom = True
    st = "PROMOTED" if prom else "SANDBOX_OK"
    _log(dbp, cycle_name, str(tgt), st, was_ref, prom, notes, "")
    return {"ok": True, "status": st, "refracted": was_ref, "promoted": prom, "refract_notes": notes, "error": ""}
