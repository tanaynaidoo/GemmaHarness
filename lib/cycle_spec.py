"""Phase 3 Cycle Spec validator, sandbox runner, atomic promoter & rollback engine."""
from __future__ import annotations

import ast, os, py_compile, shutil, subprocess, tempfile, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import ast_repairs as _rep

ALLOWED_ACTIONS = {"write_file", "patch_anchor", "ast_repair", "run_python", "scan_repo", "remove_file"}


def _rep_dict(run_id: str, goal: str, verdict: str, sb_ok: bool, rb: bool, res: list, imps: list, fails: list, human: list) -> dict[str, Any]:
    return {
        "schema": "p3_cycle_report_v1", "run_id": run_id,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "goal": goal, "overall_verdict": verdict, "sandbox_ok": sb_ok, "rolled_back": rb,
        "step_results": res, "verified_improvements": imps, "failures_and_rollbacks": fails, "needs_human_input": human,
    }


def _safe_rel(root: Path, rel: str) -> Path | None:
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        return None
    rp = root.resolve()
    tp = (rp / rel).resolve()
    try:
        tp.relative_to(rp)
    except ValueError:
        return None
    return tp


def validate_cycle_spec(root: Path, spec: dict[str, Any]) -> tuple[bool, list[str], list[str]]:
    errors, human = [], []
    goal, steps = str(spec.get("goal") or "").strip(), spec.get("steps")
    if not goal:
        errors.append("Missing cycle goal.")
    if not isinstance(steps, list) or not (1 <= len(steps) <= 20):
        return False, errors + ["steps must be 1..20 dicts."], human
    for idx, st in enumerate(steps, 1):
        if not isinstance(st, dict) or str(st.get("action") or "") not in ALLOWED_ACTIONS:
            errors.append(f"Step {idx}: invalid step or unsupported action.")
            continue
        act = str(st["action"])
        if act in ("write_file", "patch_anchor", "ast_repair", "remove_file", "run_python"):
            rel = str(st.get("target") or st.get("path") or "")
            tp = _safe_rel(root, rel)
            if tp is None:
                errors.append(f"Step {idx}: unsafe/missing path '{rel}'.")
                continue
            if act == "patch_anchor" and not st.get("old"):
                errors.append(f"Step {idx}: patch_anchor needs non-empty 'old'.")
            if rel == "bin/gharness.py" and tp.is_file() and act in ("write_file", "patch_anchor"):
                cur = tp.read_text(encoding="utf-8", errors="replace")
                cand = str(st.get("content") or "") if act == "write_file" else cur.replace(str(st.get("old") or ""), str(st.get("new") or ""), 1)
                if not _rep.check_frozen_g1_intact(cur, cand):
                    human.append(f"Frozen G1 guard blocks modifying protected region in {rel} (step {idx}).")
    return (not errors and not human), errors, human


def _exec_steps(root: Path, steps: list[dict[str, Any]], *, backup_dir: Path | None = None) -> tuple[bool, list[dict[str, Any]], list[str]]:
    results, notes = [], []
    for idx, st in enumerate(steps, 1):
        act, rel = str(st["action"]), str(st.get("target") or st.get("path") or "")
        t0, ok, msg = time.monotonic(), True, ""
        try:
            tp = _safe_rel(root, rel) if rel else None
            if act == "write_file":
                assert tp is not None
                txt = str(st.get("content") or "")
                _rep.atomic_write_python(tp, txt, backup_dir=backup_dir) if tp.suffix == ".py" else (tp.parent.mkdir(parents=True, exist_ok=True), tp.write_text(txt, encoding="utf-8"))
                msg = f"wrote:{rel}"
            elif act == "patch_anchor":
                assert tp is not None and tp.is_file()
                old_t, new_t, cur = str(st["old"]), str(st.get("new") or ""), tp.read_text(encoding="utf-8", errors="replace")
                if cur.count(old_t) != 1:
                    raise ValueError(f"anchor count={cur.count(old_t)} in {rel}")
                nxt = cur.replace(old_t, new_t, 1)
                _rep.atomic_write_python(tp, nxt, backup_dir=backup_dir) if tp.suffix == ".py" else tp.write_text(nxt, encoding="utf-8")
                msg = f"patched:{rel}"
            elif act == "ast_repair":
                assert tp is not None
                _b19_se = st.get('syntax_err')
                if not _b19_se and tp is not None and tp.is_file():
                    try:
                        ast.parse(tp.read_text(encoding='utf-8', errors='replace'), filename=str(tp))
                    except SyntaxError as _e:
                        _b19_se = {'line': _e.lineno, 'msg': _e.msg, 'text': _e.text or ''}
                chg, rn = _rep.try_deterministic_repair(tp, syntax_err=_b19_se, undef_names=st.get("undef_names"), backup_dir=backup_dir)
                msg = f"repair:{rel}:chg={chg}:{','.join(rn)}"
            elif act == "remove_file":
                assert tp is not None
                tp.unlink(missing_ok=True)
                msg = f"removed:{rel}"
            elif act == "run_python":
                assert tp is not None and tp.is_file()
                env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONPATH": str(root / "lib")}
                r = subprocess.run(["python3", str(tp)], cwd=str(root), env=env, capture_output=True, text=True, timeout=float(st.get("timeout_s") or 10.0))
                ok = r.returncode == 0
                tail = (r.stdout or r.stderr or "").strip().splitlines()[-1:]
                msg = f"rc={r.returncode} tail={tail[0][:72] if tail else ''}"
            elif act == "scan_repo":
                checked = 0
                for sub in ("bin", "lib", "tests"):
                    d = root / sub
                    if d.is_dir():
                        for pf in sorted(d.rglob("*.py")):
                            if "__pycache__" not in pf.parts:
                                ast.parse(pf.read_text(encoding="utf-8", errors="replace"))
                                py_compile.compile(str(pf), doraise=True)
                                checked += 1
                msg = f"scan_ok={checked}"
        except Exception as exc:
            ok, msg = False, f"{type(exc).__name__}: {exc}"
        results.append({"step_idx": idx, "action": act, "target": rel, "ok": ok, "detail": msg, "duration_ms": int((time.monotonic() - t0) * 1000)})
        if not ok:
            return False, results, notes
        notes.append(msg)
    return True, results, notes


def execute_cycle_spec(root: str | Path, spec: dict[str, Any], *, sandbox_first: bool = True, apply: bool = True) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    run_id = "cs_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    goal = str(spec.get("goal") or "")
    valid, errs, human = validate_cycle_spec(rp, spec)
    if not valid:
        return _rep_dict(run_id, goal, "BLOCKED", False, False, [], [], errs, human)
    steps, sandbox_ok = list(spec["steps"]), True
    if sandbox_first:
        with tempfile.TemporaryDirectory() as td:
            sb = Path(td) / "repo"
            sb.mkdir()
            for sub in ("bin", "lib", "tests", "config"):
                if (rp / sub).is_dir():
                    shutil.copytree(rp / sub, sb / sub, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak*"))
            sandbox_ok, sb_res, _ = _exec_steps(sb, steps)
            if not sandbox_ok:
                fail = sb_res[-1] if sb_res else {}
                return _rep_dict(run_id, goal, "FAIL", False, False, sb_res, [], [f"Sandbox aborted at step {fail.get('step_idx')}: {fail.get('detail')}"], [])
    if not apply:
        return _rep_dict(run_id, goal, "PASS", sandbox_ok, False, [], ["sandbox_dry_run_passed"], [], [])
    snapshots: dict[Path, bytes | None] = {}
    for st in steps:
        rel = str(st.get("target") or st.get("path") or "")
        tp = _safe_rel(rp, rel) if rel else None
        if tp is not None and tp not in snapshots and st["action"] in ("write_file", "patch_anchor", "ast_repair", "remove_file"):
            snapshots[tp] = tp.read_bytes() if tp.is_file() else None
    ok, res, notes = _exec_steps(rp, steps, backup_dir=rp / "state" / "cycle_backups" / run_id)
    if ok:
        return _rep_dict(run_id, goal, "PASS", sandbox_ok, False, res, notes, [], [])
    for tp, raw in snapshots.items():
        tp.unlink(missing_ok=True) if raw is None else (tp.parent.mkdir(parents=True, exist_ok=True), tp.write_bytes(raw))
    fail = res[-1] if res else {}
    return _rep_dict(run_id, goal, "FAIL", sandbox_ok, True, res, [], [f"Rolled back after step {fail.get('step_idx')}: {fail.get('detail')}"], [])

def is_protected_g1_target(rel: str) -> bool:
    """Return True when relative path points to Frozen-G1 host bin/gharness.py."""
    norm = str(rel or "").strip().lstrip("./").replace("\\", "/")
    return norm == "bin/gharness.py" or norm.endswith("/bin/gharness.py")
