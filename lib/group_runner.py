from __future__ import annotations

import ast
import builtins
import inspect
import json
import os
import py_compile
import sqlite3
import symtable
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

os.environ.setdefault("GEMMA_OFFLINE_ONLY", "1")
os.environ.setdefault("HARNESS_OFFLINE", "1")

_MODULE_DUNDERS = frozenset({
    "__name__",
    "__file__",
    "__doc__",
    "__package__",
    "__spec__",
    "__loader__",
    "__cached__",
    "__annotations__",
    "__builtins__",
})

_PARAM_ALIASES: dict[str, tuple[str, ...]] = {
    "domain": ("domain", "stage", "stage_name", "category", "source"),
    "query_or_error": ("query_or_error", "error_text", "signal", "error", "summary", "text", "query"),
    "attempted_rules": ("attempted_rules", "rules", "tried_rules"),
    "reason": ("reason", "error_text", "error", "summary", "category"),
    "needs_phase2_api": ("needs_phase2_api", "escalate"),
    "rule_key": ("rule_key", "rule_name", "rule_id", "name"),
    "signal": ("signal", "error_text", "query_or_error", "error", "err", "message", "msg", "summary", "text", "query"),
    "stage": ("stage", "stage_name", "domain", "source", "step", "name"),
    "stage_name": ("stage_name", "stage", "domain", "source", "step", "name"),
    "source": ("source", "stage", "stage_name", "code"),
    "error_text": ("error_text", "query_or_error", "signal", "error", "err", "message", "msg", "summary", "text", "query"),
    "error": ("error", "error_text", "query_or_error", "signal", "err", "message", "msg", "summary"),
    "summary": ("summary", "error_text", "signal", "error", "message"),
    "text": ("text", "signal", "error_text", "query", "summary"),
    "category": ("category", "kind", "domain", "error_kind", "impasse_type", "rule_type"),
    "kind": ("kind", "category", "error_kind"),
    "details": ("details", "detail", "context", "meta", "metadata", "data"),
    "detail": ("detail", "details", "context"),
    "rule_name": ("rule_name", "rule_key", "name", "rule_id"),
    "rule_id": ("rule_id", "rule_key", "rule_name", "name", "id"),
    "name": ("name", "rule_key", "rule_name", "rule_id"),
    "success": ("success", "ok", "passed", "resolved"),
    "ok": ("ok", "success", "passed"),
    "target_path": ("target_path", "target", "path", "rel_path"),
    "target": ("target", "target_path", "path"),
    "candidate_source": ("candidate_source", "code", "source"),
    "code": ("code", "candidate_source", "source"),
    "promote": ("promote", "do_promote"),
    "db_path": ("db_path", "db", "sqlite_path"),
}


def resolve_harness_root() -> Path:
    env_root = os.environ.get("HARNESS_ROOT") or os.environ.get("GEMINI_HARNESS_ROOT")
    if env_root:
        p = Path(env_root).expanduser().resolve()
        if p.exists():
            return p
    return Path(__file__).resolve().parent.parent


def ensure_harness_sys_path(root: str | Path | None = None) -> Path:
    hr = Path(root).resolve() if root else resolve_harness_root()
    hr_str = str(hr)
    if hr_str not in sys.path:
        sys.path.insert(0, hr_str)
    return hr


ensure_harness_sys_path()


def _default_db_path() -> Path:
    return resolve_harness_root() / "db" / "harness_v1.sqlite"


def lint_undefined_names(source: str, filename: str = "<string>") -> list[str]:
    """Static stdlib symtable + AST check for undefined/unbound symbol references."""
    ast.parse(source, filename=filename)
    tbl = symtable.symtable(source, filename, "exec")
    module_bound: set[str] = set(dir(builtins)) | set(_MODULE_DUNDERS)
    for sym in tbl.get_symbols():
        if sym.is_local() or sym.is_imported() or sym.is_parameter() or sym.is_assigned():
            module_bound.add(sym.get_name())

    errors: list[str] = []
    seen: set[tuple[str, str]] = set()

    def _walk(st: symtable.SymbolTable, scope_path: str) -> None:
        is_mod = st.get_type() == "module"
        for sym in st.get_symbols():
            name = sym.get_name()
            if name.startswith(".") or name == "__class__":
                continue
            if not sym.is_referenced():
                continue
            if is_mod:
                if not (
                    sym.is_local()
                    or sym.is_imported()
                    or sym.is_assigned()
                    or name in module_bound
                ):
                    key = (scope_path, name)
                    if key not in seen:
                        seen.add(key)
                        errors.append(f"{filename}:{scope_path}: undefined name '{name}'")
            else:
                if sym.is_global() and name not in module_bound:
                    key = (scope_path, name)
                    if key not in seen:
                        seen.add(key)
                        errors.append(f"{filename}:{scope_path}: undefined global '{name}'")
                elif (
                    not sym.is_local()
                    and not sym.is_free()
                    and not sym.is_global()
                    and not sym.is_imported()
                    and not sym.is_parameter()
                    and name not in module_bound
                ):
                    key = (scope_path, name)
                    if key not in seen:
                        seen.add(key)
                        errors.append(f"{filename}:{scope_path}: unbound name '{name}'")
        for child in st.get_children():
            _walk(child, f"{scope_path}.{child.get_name()}")

    _walk(tbl, "<module>")
    return errors


def lint_python_file(path: str | Path) -> dict[str, Any]:
    """Verify AST, py_compile, and undefined symbol safety for a Python file."""
    p = Path(path)
    if not p.exists():
        return {"ok": False, "path": str(p), "errors": [f"File not found: {p}"]}
    try:
        src = p.read_text(encoding="utf-8")
        ast.parse(src, filename=str(p))
        py_compile.compile(str(p), doraise=True)
        errs = lint_undefined_names(src, filename=p.name)
        return {"ok": not errs, "path": str(p), "errors": errs}
    except Exception as exc:
        return {"ok": False, "path": str(p), "errors": [f"{type(exc).__name__}: {exc}"]}


def ensure_group_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cycle_group_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            group_name TEXT NOT NULL,
            status TEXT NOT NULL,
            tasks_total INTEGER NOT NULL,
            tasks_passed INTEGER NOT NULL,
            tasks_failed INTEGER NOT NULL,
            offline_only INTEGER NOT NULL DEFAULT 1,
            summary TEXT NOT NULL,
            details_json TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _call_compat(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    sig = inspect.signature(fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if has_var_kw:
        return fn(*args, **kwargs)

    filtered: dict[str, Any] = {}
    pos_args: list[Any] = list(args)
    param_list = list(params.values())
    bound_pos_names = {p.name for p in param_list[: len(pos_args)]}
    fallback_val = (
        kwargs.get("signal")
        or kwargs.get("error_text")
        or kwargs.get("stage")
        or kwargs.get("summary")
        or kwargs.get("text")
        or ""
    )

    for pname, param in params.items():
        if pname in bound_pos_names:
            continue
        if pname in kwargs:
            filtered[pname] = kwargs[pname]
            continue
        matched = False
        for alias in _PARAM_ALIASES.get(pname, ()):
            if alias in kwargs:
                filtered[pname] = kwargs[alias]
                matched = True
                break
        if (
            not matched
            and param.default is inspect.Parameter.empty
            and param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        ):
            filtered[pname] = [] if pname == "attempted_rules" else fallback_val

    for idx, param in enumerate(param_list):
        if idx >= len(pos_args) and param.kind == inspect.Parameter.POSITIONAL_ONLY:
            if param.name in filtered:
                pos_args.append(filtered.pop(param.name))
            elif param.default is inspect.Parameter.empty:
                pos_args.append([] if param.name == "attempted_rules" else fallback_val)

    return fn(*pos_args, **filtered)


def _run_shielded(
    fn: Callable[..., Any],
    *args: Any,
    stage_name: str,
    stage_idx: int,
    db_path: Path,
) -> tuple[bool, Any, str]:
    try:
        from lib import batch_crash_shield as shield
        runner = getattr(shield, "run_guarded_stage", None)
    except Exception:
        runner = None

    if callable(runner):
        try:
            res = runner(
                lambda *a, **_kw: fn(*a),
                *args,
                stage_idx=stage_idx,
                stage_cmd=stage_name,
                db_path=str(db_path),
            )
            if isinstance(res, tuple) and len(res) >= 2 and isinstance(res[0], bool):
                ok = bool(res[0])
                payload = res[1]
                err = str(res[2]) if len(res) > 2 and res[2] else ""
                return ok, payload, err
            if isinstance(res, dict) and "ok" in res:
                ok = bool(res.get("ok"))
                payload = res.get("result", res.get("data", res))
                err = str(res.get("error", ""))
                return ok, payload, err
            return True, res, ""
        except Exception as exc:
            return False, None, f"{type(exc).__name__}: {exc}"

    try:
        return True, fn(*args), ""
    except Exception as exc:
        return False, None, f"{type(exc).__name__}: {exc}"


def _extract_strategy_info(strat: Any) -> tuple[str, str]:
    if isinstance(strat, list) and strat:
        strat = strat[0]
    if isinstance(strat, dict):
        text = str(
            strat.get("strategy")
            or strat.get("action")
            or strat.get("recommendation")
            or strat.get("summary")
            or ""
        )
        rule = str(
            strat.get("rule_key")
            or strat.get("rule_id")
            or strat.get("name")
            or strat.get("rule_name")
            or strat.get("rule")
            or ""
        )
        return text, rule
    if strat is not None:
        return str(strat), ""
    return "", ""


def run_offline_cycle_group(
    group_name: str,
    tasks: list[dict[str, Any]],
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    ensure_harness_sys_path()
    from lib import cycle_sandbox as sandbox
    from lib import nl_code_parser as nlp
    from lib import specialist_engine as sp

    dbp = Path(db_path) if db_path else _default_db_path()
    dbp.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(dbp), timeout=5) as conn:
        ensure_group_schema(conn)
    _call_compat(sp.seed_default_rules, db_path=dbp)

    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0

    for idx, task in enumerate(tasks, start=1):
        kind = str(task.get("kind", "")).strip().lower()
        tname = str(task.get("name") or f"{kind or 'task'}_{idx}")
        t_ok = False
        detail: Any = None
        err_msg = ""

        if kind == "parse_nl":
            text = str(task.get("text", ""))
            ok, res, err = _run_shielded(
                lambda txt, dp: nlp.nl_to_directive(txt, db_path=dp),
                text,
                dbp,
                stage_name=tname,
                stage_idx=idx,
                db_path=dbp,
            )
            t_ok = bool(ok and isinstance(res, dict) and res.get("ok", True))
            detail = res
            err_msg = err or ("" if t_ok else str((res or {}).get("error", "parse_nl failed")))

        elif kind == "parse_code":
            text = str(task.get("text", ""))
            ok, res, err = _run_shielded(
                lambda txt, dp: nlp.parse_bidirectional(txt, db_path=dp),
                text,
                dbp,
                stage_name=tname,
                stage_idx=idx,
                db_path=dbp,
            )
            t_ok = bool(ok and isinstance(res, dict) and res.get("ok", True))
            detail = res
            err_msg = err or ("" if t_ok else str((res or {}).get("error", "parse_code failed")))

        elif kind == "sandbox_script":
            target = str(task.get("target", "scripts/_mock_task.py"))
            code = str(task.get("code", ""))
            promote = bool(task.get("promote", False))
            try:
                lint_errs = lint_undefined_names(code, filename=target)
            except SyntaxError as exc:
                lint_errs = [f"{target}: SyntaxError: {exc}"]

            if lint_errs:
                t_ok = False
                err_msg = "; ".join(lint_errs)
                strat = _call_compat(
                    sp.recommend_strategy,
                    signal=err_msg,
                    domain="sandbox_lint",
                    error_text=err_msg,
                    db_path=dbp,
                )
                _, matched_rule = _extract_strategy_info(strat)
                _call_compat(
                    sp.log_impasse,
                    domain="sandbox_lint",
                    query_or_error=err_msg,
                    attempted_rules=[matched_rule] if matched_rule else [],
                    reason="undefined_name_or_syntax",
                    needs_phase2_api=False,
                    stage=tname,
                    signal=err_msg,
                    error_text=err_msg,
                    category="undefined_name_or_syntax",
                    details={"target": target, "lint_errors": lint_errs},
                    db_path=dbp,
                )
                detail = {"lint_errors": lint_errs, "strategy": strat}
            else:
                ok, res, err = _run_shielded(
                    lambda tgt, src, prom, dp: sandbox.run_sandbox_cycle(
                        tgt,
                        src,
                        promote=prom,
                        db_path=dp,
                    ),
                    target,
                    code,
                    promote,
                    dbp,
                    stage_name=tname,
                    stage_idx=idx,
                    db_path=dbp,
                )
                res_ok = bool(
                    isinstance(res, dict)
                    and (res.get("ok") is True or res.get("status") in ("OK", "PASS", "SANDBOX_OK", "REFRACTED_OK"))
                )
                t_ok = bool(ok and res_ok)
                detail = res
                if not t_ok:
                    err_msg = err or str((res or {}).get("error") or (res or {}).get("summary") or "sandbox rejected")
                    _call_compat(
                        sp.log_impasse,
                        domain="sandbox_cycle",
                        query_or_error=err_msg,
                        attempted_rules=[],
                        reason="sandbox_rejected",
                        needs_phase2_api=True,
                        stage=tname,
                        signal=err_msg,
                        error_text=err_msg,
                        category="sandbox_rejected",
                        details={"target": target},
                        db_path=dbp,
                    )

        elif kind == "remediate":
            err_text = str(task.get("error_text", ""))
            ok, strat, err = _run_shielded(
                lambda et, dp: _call_compat(sp.recommend_strategy, signal=et, error_text=et, db_path=dp),
                err_text,
                dbp,
                stage_name=tname,
                stage_idx=idx,
                db_path=dbp,
            )
            strat_txt, matched_rule = _extract_strategy_info(strat)
            honest = _call_compat(
                nlp.format_offline_honest,
                err_text,
                raw_hits=[strat_txt] if strat_txt else [],
                db_path=dbp,
            )
            if matched_rule and task.get("record_success", True):
                _call_compat(
                    sp.record_rule_outcome,
                    rule_key=matched_rule,
                    rule_name=matched_rule,
                    rule_id=matched_rule,
                    success=True,
                    db_path=dbp,
                )
            t_ok = bool(ok and strat is not None and "tbl:" not in str(honest))
            detail = {"strategy": strat, "honest": honest}
            err_msg = err if not t_ok else ""

        else:
            t_ok = False
            err_msg = f"Unsupported offline cycle task kind: {kind!r}"
            _call_compat(
                sp.log_impasse,
                domain="cycle_runner",
                query_or_error=err_msg,
                attempted_rules=[],
                reason="unknown_task_kind",
                needs_phase2_api=False,
                stage=tname,
                signal=err_msg,
                error_text=err_msg,
                category="unknown_task_kind",
                db_path=dbp,
            )

        if t_ok:
            passed += 1
        else:
            failed += 1
        results.append({
            "index": idx,
            "name": tname,
            "kind": kind,
            "ok": t_ok,
            "error": err_msg,
            "detail": detail,
        })

    total = len(tasks)
    status = "OK" if failed == 0 else ("PARTIAL" if passed > 0 else "FAILED")
    summary = f"Offline cycle group '{group_name}': {passed}/{total} tasks passed ({status})."
    with sqlite3.connect(str(dbp), timeout=5) as conn:
        ensure_group_schema(conn)
        conn.execute(
            """
            INSERT INTO cycle_group_runs
            (ts, group_name, status, tasks_total, tasks_passed, tasks_failed, offline_only, summary, details_json)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                time.time(),
                group_name,
                status,
                total,
                passed,
                failed,
                summary,
                json.dumps(results, default=str)[:8000],
            ),
        )
        conn.commit()

    return {
        "ok": failed == 0,
        "status": status,
        "group_name": group_name,
        "passed": passed,
        "failed": failed,
        "total": total,
        "results": results,
        "summary": summary,
    }


def run_preset_cycle(preset: str = "health", *, db_path: str | Path | None = None) -> dict[str, Any]:
    key = (preset or "health").strip().lower()
    if key in ("health", "default", "smoke"):
        tasks = [
            {"kind": "parse_nl", "name": "nl_status", "text": "show parser debug traces"},
            {"kind": "parse_code", "name": "code_check", "text": "$check :lib/group_runner.py"},
            {"kind": "remediate", "name": "remediate_path", "error_text": "ModuleNotFoundError: No module named 'lib'"},
        ]
    else:
        tasks = [
            {"kind": "parse_nl", "name": "nl_roundtrip", "text": str(preset)},
            {"kind": "parse_code", "name": "code_roundtrip", "text": "$check :lib/nl_code_parser.py"},
        ]
    return run_offline_cycle_group(f"preset:{key}", tasks, db_path=db_path)


def run_self_tests(db_path: str | Path | None = None) -> dict[str, Any]:
    ensure_harness_sys_path()
    from lib import nl_code_parser as nlp

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        tdb = Path(db_path) if db_path else (tmp / "test_group.sqlite")

        good_src = (
            "from __future__ import annotations\n"
            "import os\n"
            "_sigs = ['a']\n"
            "def f(x: str) -> int:\n"
            "    try:\n"
            "        return len(_sigs) + len(os.path.basename(x))\n"
            "    except Exception as exc:\n"
            "        _ = str(exc)\n"
            "        return 0\n"
        )
        bad_src = "_sigs = ['a']\ndef f():\n    return len(__sigs) + len(missing_x)\n"
        checks["t1_lint"] = (
            lint_undefined_names(good_src, "good.py") == []
            and len(lint_undefined_names(bad_src, "bad.py")) == 2
        )

        r2 = run_offline_cycle_group(
            "t2_cycle_group",
            [
                {"kind": "parse_nl", "name": "nl", "text": "check status of parser_token_traces"},
                {"kind": "parse_code", "name": "code", "text": "$check :lib/nl_code_parser.py"},
                {
                    "kind": "sandbox_script",
                    "name": "sb_ok",
                    "target": str(tmp / "ok_mod.py"),
                    "code": "def add(a: int, b: int) -> int:\n    return a + b\n",
                    "promote": False,
                },
                {"kind": "remediate", "name": "rem", "error_text": "ModuleNotFoundError: No module named 'lib'"},
            ],
            db_path=tdb,
        )
        checks["t2_cycle_4_4"] = r2["ok"] and r2["passed"] == 4 and r2["total"] == 4

        r3 = run_offline_cycle_group(
            "t3_reject_impasse",
            [
                {
                    "kind": "sandbox_script",
                    "name": "sb_bad",
                    "target": str(tmp / "bad_mod.py"),
                    "code": "_sigs = [1]\ndef broken():\n    return __sigs\n",
                    "promote": False,
                }
            ],
            db_path=tdb,
        )
        with sqlite3.connect(str(tdb), timeout=5) as conn:
            imp_cnt = conn.execute("SELECT COUNT(*) FROM specialist_impasses").fetchone()[0]
        checks["t3_reject_impasse"] = (not r3["ok"]) and r3["failed"] == 1 and imp_cnt >= 1

        with sqlite3.connect(str(tdb), timeout=5) as conn:
            grp_cnt = conn.execute("SELECT COUNT(*) FROM cycle_group_runs").fetchone()[0]
        honest = nlp.format_offline_honest("group summary", raw_hits=["run ok"], db_path=tdb)
        checks["t4_db_log"] = grp_cnt >= 2 and "tbl:" not in honest

    passed = sum(1 for v in checks.values() if v)
    total = len(checks)
    return {"ok": passed == total, "passed": passed, "total": total, "checks": checks}
