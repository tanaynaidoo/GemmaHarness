from __future__ import annotations
import ast, base64, binascii, os, re, shutil, sqlite3, sys, traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_DEFAULT_ROOT = Path(os.environ.get("GHARNESS_HOME") or Path(__file__).resolve().parent.parent)
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_BP_RE = re.compile(r"\x1b\[20[01]~")
_B64_RE = re.compile(r"b64:([A-Za-z0-9+/=]+)")
_CREATE_PY_RE = re.compile(r"\$create\b[^\n]*?:([^\s'\"]+\.py)\s+b64:([A-Za-z0-9+/=]+)")
_ORPHAN_NUM_RE = re.compile(r"^\s*\d+\.\s*$")
_DDL = (
    "CREATE TABLE IF NOT EXISTS batch_guard_events("
    "id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT NOT NULL,batch_num INTEGER,"
    "stage_idx INTEGER,stage_cmd TEXT NOT NULL DEFAULT '',event_type TEXT NOT NULL,"
    "severity TEXT NOT NULL DEFAULT 'INFO',target_path TEXT NOT NULL DEFAULT '',"
    "summary TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',recovered INTEGER NOT NULL DEFAULT 0);"
    "CREATE INDEX IF NOT EXISTS idx_bge_ts ON batch_guard_events(ts);"
)
_PROTECTED = {"ui_views.py": ["/mode"], "gharness.py": ["P1_PASTE_GUARD", "/mode"], "batch_orchestrator.py": ["G2_PREFLIGHT_HOOK_BEGIN"]}

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def resolve_harness_root(hint: str | Path | None = None) -> Path:
    if hint is not None:
        return Path(hint).resolve()
    er = os.environ.get("HARNESS_ROOT", "").strip()
    if er and Path(er).exists():
        return Path(er).resolve()
    here = Path(__file__).resolve()
    if here.parent.name == "lib" and (here.parent.parent / "bin").exists():
        return here.parent.parent
    return _DEFAULT_ROOT if _DEFAULT_ROOT.exists() else here.parent.parent

def ensure_harness_sys_path(harness_root: str | Path | None = None) -> Path:
    root = resolve_harness_root(harness_root)
    for p in (str(root / "lib"), str(root)):
        if p not in sys.path:
            sys.path.insert(0, p)
    return root

def build_clean_subprocess_env(harness_root: str | Path | None = None, offline: bool = True) -> dict[str, str]:
    root = resolve_harness_root(harness_root)
    env = os.environ.copy()
    parts = [str(root), str(root / "lib")]
    for seg in env.get("PYTHONPATH", "").split(os.pathsep):
        if seg and seg not in parts:
            parts.append(seg)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONWARNINGS"] = "error::SyntaxWarning"
    if offline:
        env["GEMMA_OFFLINE_ONLY"] = "1"
        env["HARNESS_OFFLINE"] = "1"
    return env

def ensure_guard_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_DDL)
    conn.commit()

def record_guard_event(event_type: str, summary: str, *, severity: str = "INFO", batch_num: int | None = None, stage_idx: int | None = None, stage_cmd: str = "", target_path: str = "", detail: str = "", recovered: bool = False, db_path: str | Path | None = None, log_path: str | Path | None = None, harness_root: str | Path | None = None) -> None:
    root = resolve_harness_root(harness_root)
    dbp = Path(db_path) if db_path is not None else (root / "db" / "harness_v1.sqlite")
    logp = Path(log_path) if log_path is not None else (root / "logs" / "batch_crashes.log")
    ts, rec_i = _now(), (1 if recovered else 0)
    try:
        dbp.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(dbp), timeout=5.0)
        try:
            ensure_guard_schema(conn)
            conn.execute("INSERT INTO batch_guard_events(ts,batch_num,stage_idx,stage_cmd,event_type,severity,target_path,summary,detail,recovered) VALUES(?,?,?,?,?,?,?,?,?,?)", (ts, batch_num, stage_idx, stage_cmd[:120], event_type[:64], severity[:16], str(target_path)[:240], summary[:400], detail[:4000], rec_i))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass
    try:
        logp.parent.mkdir(parents=True, exist_ok=True)
        with open(logp, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"[{ts}] {severity} {event_type} batch={batch_num} stage={stage_idx} rec={rec_i} target={target_path} {summary}\n")
            if detail:
                fh.write(detail.rstrip() + "\n")
    except Exception:
        pass

def sanitize_batch_input(raw_text: str) -> tuple[str, dict[str, Any]]:
    if raw_text is None:
        return "", {"stripped_bracketed_paste": 0, "stripped_ansi": 0, "removed_bad_chars": 0, "duped_nums_fixed": 0}
    s = str(raw_text)
    bp = len(_BP_RE.findall(s))
    s = _BP_RE.sub("", s)
    an = len(_ANSI_RE.findall(s))
    s = _ANSI_RE.sub("", s).replace("\r\n", "\n").replace("\r", "\n")
    bad, out = 0, []
    for ch in s:
        o = ord(ch)
        if ch == "\ufffd" or o == 0 or (o < 32 and ch not in "\t\n"):
            bad += 1
        else:
            out.append(ch)
    s = "".join(out)
    s2, dup = re.subn(r"(^|\s)(\d+)\.\s+\2\.\s+(?=\$)", r"\g<1>\2. ", s)
    return s2.strip(), {"stripped_bracketed_paste": bp, "stripped_ansi": an + bp, "removed_bad_chars": bad, "duped_nums_fixed": dup}

def validate_b64_tokens_in_text(text: str) -> dict[str, Any]:
    errs, chk, pyc = [], 0, 0
    for idx, tok in enumerate(_B64_RE.findall(text or ""), 1):
        chk += 1
        if len(tok) % 4 != 0:
            errs.append(f"tok#{idx}:bad_len"); continue
        try:
            dec = base64.b64decode(tok, validate=True).decode("utf-8", errors="strict")
        except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
            errs.append(f"tok#{idx}:{type(exc).__name__}"); continue
        if "\ufffd" in dec or "\x00" in dec or any(ord(c) < 32 and c not in "\t\n\r" for c in dec):
            errs.append(f"tok#{idx}:bad_ctrl")
    for m in _CREATE_PY_RE.finditer(text or ""):
        tgt, tok = m.group(1), m.group(2)
        if len(tok) % 4 != 0:
            continue
        try:
            ast.parse(base64.b64decode(tok, validate=True).decode("utf-8", errors="strict"), filename=tgt)
            pyc += 1
        except Exception as exc:
            errs.append(f"ast({tgt}):{type(exc).__name__}:{exc}")
    return {"ok": not errs, "tokens_checked": chk, "py_ast_checked": pyc, "errors": errs}

def validate_stage_list(stages: list[Any]) -> tuple[list[Any], list[str]]:
    kept, warns = [], []
    for st in stages:
        raw = st.strip() if isinstance(st, str) else (str(st.get("raw") or st.get("cmd") or st.get("text") or "").strip() if isinstance(st, dict) else "__KEEP__")
        if raw != "__KEEP__" and (not raw or _ORPHAN_NUM_RE.match(raw)):
            warns.append(f"dropped:{raw!r}")
        else:
            kept.append(st)
    return kept, warns

def protected_markers_intact(target_path: str | Path, new_source: str, required_markers: list[str] | None = None) -> tuple[bool, list[str]]:
    marks = list(required_markers or _PROTECTED.get(Path(target_path).name, []))
    miss = [m for m in marks if m not in new_source]
    return not miss, miss

def snapshot_for_rollback(target_path: str | Path) -> Path | None:
    p = Path(target_path)
    if not p.is_file():
        return None
    bak = p.with_name(p.name + ".batch_crash_bak")
    shutil.copy2(str(p), str(bak))
    return bak

def restore_rollback_backup(target_path: str | Path, backup_path: str | Path | None = None) -> bool:
    p = Path(target_path)
    bak = Path(backup_path) if backup_path is not None else p.with_name(p.name + ".batch_crash_bak")
    if not bak.exists():
        return False
    tmp = p.with_name(p.name + ".restore_tmp")
    shutil.copy2(str(bak), str(tmp))
    os.replace(str(tmp), str(p))
    return True

def run_guarded_stage(fn: Callable[..., Any], *args: Any, stage_idx: int = 0, stage_cmd: str = "", batch_num: int | None = None, target_path: str | Path | None = None, db_path: str | Path | None = None, harness_root: str | Path | None = None, **kwargs: Any) -> dict[str, Any]:
    ensure_harness_sys_path(harness_root)
    bak = snapshot_for_rollback(target_path) if target_path is not None else None
    try:
        return {"ok": True, "result": fn(*args, **kwargs), "error": "", "recovered": False, "rolled_back": False}
    except Exception as exc:
        rb = restore_rollback_backup(target_path, bak) if (target_path is not None and bak is not None) else False
        msg = f"{type(exc).__name__}: {exc}"
        record_guard_event("stage_exception", msg, severity="ERROR", batch_num=batch_num, stage_idx=stage_idx, stage_cmd=stage_cmd, target_path=str(target_path or ""), detail=traceback.format_exc(), recovered=True, db_path=db_path, harness_root=harness_root)
        return {"ok": False, "result": None, "error": msg, "recovered": True, "rolled_back": rb}

def run_self_tests(tmp_dir: str | Path | None = None) -> dict[str, Any]:
    import tempfile as _tf
    det = []
    def _run(td: Path) -> None:
        dbp = td / "t.sqlite"
        sc, sm = sanitize_batch_input("\x1b[200~1. 1. $snapshot :a.py\x1b[201~\r\n")
        assert sc == "1. $snapshot :a.py" and sm["duped_nums_fixed"] == 1
        det.append("t1_san")
        g, b = base64.b64encode(b"x=1\n").decode(), base64.b64encode(b"def bad(:\n").decode()
        assert validate_b64_tokens_in_text(f"1. $create -c :a.py b64:{g}")["ok"]
        assert not validate_b64_tokens_in_text(f"1. $create -c :b.py b64:{b}")["ok"]
        det.append("t2_b64")
        kept, warns = validate_stage_list(["1.", "2. ", "$snapshot :a.py"])
        assert len(kept) == 1 and len(warns) == 2
        det.append("t3_orphan")
        assert not protected_markers_intact(td / "ui_views.py", "pass")[0]
        assert protected_markers_intact(td / "ui_views.py", "'/mode'")[0]
        det.append("t4_marks")
        tgt = td / "s.py"; tgt.write_text("SAFE=1\n", encoding="utf-8")
        def _boom():
            tgt.write_text("BAD=(\n", encoding="utf-8"); raise RuntimeError("boom")
        r = run_guarded_stage(_boom, stage_idx=1, stage_cmd="$run", batch_num=15, target_path=tgt, db_path=dbp, harness_root=td)
        assert not r["ok"] and r["recovered"] and tgt.read_text() == "SAFE=1\n"
        c = sqlite3.connect(str(dbp), timeout=5); cnt = c.execute("SELECT COUNT(*) FROM batch_guard_events WHERE recovered=1").fetchone()[0]; c.close()
        assert cnt >= 1
        det.append("t5_rb_db")
        env = build_clean_subprocess_env(harness_root=td, offline=True)
        assert str(td) in env["PYTHONPATH"] and env["GEMMA_OFFLINE_ONLY"] == "1"
        det.append("t6_env")
    if tmp_dir is not None:
        _run(Path(tmp_dir))
    else:
        with _tf.TemporaryDirectory(prefix="p1_sh_") as d:
            _run(Path(d))
    return {"ok": len(det) == 6, "passed": len(det), "total": 6, "details": det}
