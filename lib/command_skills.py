#!/usr/bin/env python3
import ast
import glob
import json
import os
import re
import sqlite3
import sys
import time

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB_DIR = os.path.join(HARNESS_ROOT, "lib")
LOGS_DIR = os.path.expanduser("~/Gemini/groupmanager/logs")
BAK_DIR = os.path.join(HARNESS_ROOT, "backups")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import harness_group_ui as hgui  # noqa: E402
import probe_helpers as g30  # noqa: E402
import readiness_snapshot as g32  # noqa: E402

SKIP_DIRS = {"backups", "__pycache__", ".git", "stages", "past_registries", "artifacts", "logs", "reports", "scripts", "ui_drafts", "group_cycle"}


def _iter_py_files(root: str) -> list[str]:
    found: list[str] = []
    for cur_root, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in sorted(filenames):
            if fn.endswith(".py"):
                found.append(os.path.join(cur_root, fn))
    return found


def _mem_available_kb() -> int:
    try:
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1])
    except OSError:
        pass
    return 0


_G21_AUDIT_CACHE: dict = {}

def skill_workspace_audit(target_dir: str | None = None) -> dict:
    _root_key = os.path.expanduser(target_dir or (os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    _now = time.monotonic()
    _hit = _G21_AUDIT_CACHE.get(_root_key)
    if _hit and (_now - _hit[0]) < 3.0:
        return dict(_hit[1])
    root = os.path.expanduser(target_dir or (os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    py_files = _iter_py_files(root)
    total_lines = 0
    ast_ok = 0
    symbols: dict[str, list[str]] = {}
    for fp in py_files:
        try:
            src = open(fp, encoding="utf-8", errors="replace").read()
            tree = ast.parse(src, filename=fp)
            ast_ok += 1
            total_lines += len(src.splitlines())
            defs = [
                n.name for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            ]
            if defs:
                symbols[os.path.basename(fp)] = defs[:12]
        except Exception:
            pass
    _audit_res = {
        "ok": True,
        "root": root,
        "py_files": len(py_files),
        "ast_ok": ast_ok,
        "total_lines": total_lines,
        "symbol_modules": len(symbols),
        "symbols_sample": dict(list(symbols.items())[:5]),
        "api_tokens_used": 0,
    }
    _G21_AUDIT_CACHE[_root_key] = (time.monotonic(), dict(_audit_res))
    return _audit_res


def skill_find_symbols(query: str, target_dir: str | None = None, limit: int = 20) -> dict:
    q = (query or "").strip().lower()
    root = os.path.expanduser(target_dir or (os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    matches: list[dict] = []
    for fp in _iter_py_files(root):
        try:
            src = open(fp, encoding="utf-8", errors="replace").read()
            tree = ast.parse(src, filename=fp)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if not q or q in node.name.lower():
                        matches.append({
                            "file": os.path.relpath(fp, root),
                            "symbol": node.name,
                            "line": getattr(node, "lineno", 0),
                        })
                        if len(matches) >= max(1, min(limit, 50)):
                            return {
                                "ok": True,
                                "query": query,
                                "count": len(matches),
                                "matches": matches,
                                "api_tokens_used": 0,
                            }
        except Exception:
            pass
    return {
        "ok": True,
        "query": query,
        "count": len(matches),
        "matches": matches,
        "api_tokens_used": 0,
    }


def skill_grep_files(pattern: str, target_dir: str | None = None, limit: int = 25) -> dict:
    root = os.path.expanduser(target_dir or (os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    rx = re.compile(pattern)
    hits: list[dict] = []
    cap = max(1, min(limit, 50))
    for fp in _iter_py_files(root):
        try:
            lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for idx, line in enumerate(lines, 1):
            if rx.search(line):
                hits.append({
                    "file": os.path.relpath(fp, root),
                    "line": idx,
                    "snippet": line.strip()[:120],
                })
                if len(hits) >= cap:
                    return {
                        "ok": True,
                        "pattern": pattern,
                        "count": len(hits),
                        "capped": True,
                        "hits": hits,
                        "api_tokens_used": 0,
                    }
    return {
        "ok": True,
        "pattern": pattern,
        "count": len(hits),
        "capped": False,
        "hits": hits,
        "api_tokens_used": 0,
    }


def skill_query_v05_builder(group_num: int = 1, track_slug: str = "g25_skills") -> dict:
    built = hgui.build_offline_group_run(group_num=group_num, track_slug=track_slug, stage_count=10)
    mat = hgui.materialize_offline_group_v05(group_num=group_num, track_slug=track_slug)
    rm = hgui.plan_110_stage_offline_roadmap(total_stages=110, stages_per_group=10)
    return {
        "ok": bool(built.get("ok") and mat.get("ok") and rm.get("ok")),
        "group_id": mat.get("group_id"),
        "stage_count": len(built.get("stages") or []),
        "scripts_written": mat.get("scripts_written"),
        "roadmap_groups": rm.get("groups_count"),
        "roadmap_stages": rm.get("total_stages"),
        "api_tokens_used": 0,
    }


def skill_batch_and_lookup(expressions: list[str] | None = None) -> dict:
    exprs = expressions or [
        "32 * 4",
        "100 / 0",
        "run rule ram_budget_mb",
        "run rule missing_skill_rule",
        "kb missing_skill_symbol",
    ]
    results = []
    for item in exprs:
        results.append({"input": item, "output": str(hgui.evaluate_offline_item(item))})
    return {"ok": True, "count": len(results), "results": results, "api_tokens_used": 0}


def skill_record_run(skill_name: str, summary: dict, max_entries: int = 200) -> str:
    os.makedirs(LOGS_DIR, exist_ok=True)
    ledger_fp = os.path.join(LOGS_DIR, "g22_skill_ledger.jsonl")
    entry = {
        "ts": int(time.time()),
        "skill": skill_name,
        "ok": bool(summary.get("ok", True)),
        "api_tokens_used": 0,
    }
    lines: list[str] = []
    if os.path.isfile(ledger_fp):
        lines = [ln for ln in open(ledger_fp, encoding="utf-8", errors="replace").read().splitlines() if ln.strip()]
    lines.append(json.dumps(entry))
    if len(lines) > max_entries:
        lines = lines[-max_entries:]
    with open(ledger_fp, "w", encoding="utf-8", newline="\n") as lf:
        lf.write("\n".join(lines) + "\n")
    return ledger_fp


def skill_recent_runs(limit: int = 10) -> dict:
    ledger_fp = os.path.join(LOGS_DIR, "g22_skill_ledger.jsonl")
    rows: list[dict] = []
    failures = 0
    if os.path.isfile(ledger_fp):
        raw_lines = [ln for ln in open(ledger_fp, encoding="utf-8", errors="replace").read().splitlines() if ln.strip()]
        for ln in raw_lines[-max(1, min(limit, 50)) :]:
            try:
                obj = json.loads(ln)
                rows.append(obj)
                if not obj.get("ok", True):
                    failures += 1
            except json.JSONDecodeError:
                failures += 1
    return {
        "ok": failures == 0,
        "recent_count": len(rows),
        "recent_failures": failures,
        "recent": rows,
        "api_tokens_used": 0,
    }


def skill_ledger_status() -> dict:
    ledger_fp = os.path.join(LOGS_DIR, "g22_skill_ledger.jsonl")
    entries = 0
    if os.path.isfile(ledger_fp):
        entries = sum(1 for ln in open(ledger_fp, encoding="utf-8", errors="replace") if ln.strip())
    baks = len(glob.glob(os.path.join(BAK_DIR, "*"))) if os.path.isdir(BAK_DIR) else 0
    return {
        "ok": os.path.isdir(BAK_DIR) and baks >= 1,
        "ledger_path": ledger_fp,
        "ledger_entries": entries,
        "backups_count": baks,
        "api_tokens_used": 0,
    }


_G21_HEALTH_CACHE: dict = {}

def skill_health_and_bounds() -> dict:
    _now = time.monotonic()
    _hit = _G21_HEALTH_CACHE.get('h')
    if _hit and (_now - _hit[0]) < 3.0:
        return dict(_hit[1])
    con = sqlite3.connect(f"file:{g30.DB_FILE}?mode=ro", uri=True, timeout=5)
    ic = con.execute("PRAGMA quick_check").fetchone()[0]
    m32 = con.execute("SELECT COUNT(*) FROM g32_api_mode").fetchone()[0]
    m33 = con.execute("SELECT COUNT(*) FROM g33_api_disconnect").fetchone()[0]
    con.close()
    cm = g32.gh5_classified_metrics()
    ci_status, _ = g30.run_ci_probe()
    z = 0
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            st_p = os.path.join("/proc", pid, "stat")
            try:
                stat_txt = open(st_p, encoding="utf-8", errors="replace").read()
                rparen = stat_txt.rfind(")")
                if rparen != -1:
                    fields = stat_txt[rparen + 2 :].split()
                    if fields and fields[0] == "Z":
                        z += 1
            except OSError:
                pass
    _health_res = {
        "ok": ic == "ok" and m32 <= 40 and m33 <= 40 and ci_status == "passed" and z == 0,
        "sqlite_integrity": ic,
        "g32_rows": m32,
        "g33_rows": m33,
        "impasse_429": cm.get("cloud_quota_429_impasses"),
        "impasse_503": cm.get("cloud_transient_503_impasses"),
        "true_local_impasses": cm.get("true_local_open_impasses"),
        "ci_status": ci_status,
        "zombies": z,
        "api_tokens_used": 0,
        "ts": int(time.time()),
    }
    _G21_HEALTH_CACHE["h"] = (time.monotonic(), dict(_health_res))
    return _health_res


def skill_assistant_ready_for_stress(min_mem_avail_kb: int = 180000) -> dict:
    health = skill_health_and_bounds()
    audit = skill_workspace_audit(HARNESS_ROOT)
    recent = skill_recent_runs(limit=10)
    avail_kb = _mem_available_kb()
    ast_all_ok = audit.get("py_files", 0) > 0 and audit.get("ast_ok") == audit.get("py_files")
    ram_ok = avail_kb >= min_mem_avail_kb
    ready = bool(health.get("ok") and ast_all_ok and recent.get("ok") and ram_ok)
    return {
        "ok": ready,
        "ready_for_stress_and_seal": ready,
        "mem_available_kb": avail_kb,
        "min_mem_avail_kb": min_mem_avail_kb,
        "ram_ok": ram_ok,
        "ast_all_ok": ast_all_ok,
        "py_files": audit.get("py_files"),
        "recent_failures": recent.get("recent_failures"),
        "ci_status": health.get("ci_status"),
        "zombies": health.get("zombies"),
        "api_tokens_used": 0,
    }


def skill_assistant_digest() -> dict:
    audit = skill_workspace_audit(HARNESS_ROOT)
    ledger = skill_ledger_status()
    health = skill_health_and_bounds()
    ready = skill_assistant_ready_for_stress(min_mem_avail_kb=180000)
    return {
        "ok": bool(audit.get("ok") and ledger.get("ok") and ready.get("ok")),
        "db_ok": (health.get("sqlite_integrity") == "ok"),
        "health": health,
        "py_files": audit.get("py_files"),
        "total_lines": audit.get("total_lines"),
        "symbol_modules": audit.get("symbol_modules"),
        "ledger_entries": ledger.get("ledger_entries"),
        "backups_count": ledger.get("backups_count"),
        "mem_available_kb": ready.get("mem_available_kb"),
        "ready_for_feature_mass_probe": ready.get("ready_for_stress_and_seal"),
        "api_tokens_used": 0,
    }
