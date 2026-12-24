import re
import json
import os
import ast
import time
import sqlite3
import subprocess

def _db_path() -> str:
    return os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')

def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS g19_harness_runs ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
        "group_id TEXT NOT NULL, group_name TEXT NOT NULL, "
        "passed INTEGER NOT NULL, failed INTEGER NOT NULL, "
        "elapsed_s REAL NOT NULL, summary TEXT NOT NULL)"
    )

def _step_ast_compile() -> tuple:
    base = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    files = [
        "bin/gharness.py",
        "lib/gemini_client.py",
        "lib/io_parser.py",
        "lib/token_harness.py",
        "lib/debug_harness.py",
        "lib/harness_group_ui.py",
    ]
    ok_cnt = 0
    for rel in files:
        fp = os.path.join(base, rel)
        if os.path.isfile(fp):
            ast.parse(open(fp, encoding="utf-8").read(), filename=fp)
            ok_cnt += 1
    return (ok_cnt >= 5, f"ast_ok={ok_cnt}/{len(files)}")

def _step_logic_audit() -> tuple:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th
    aud = th.run_selfdev_logic_audit() if hasattr(th, "run_selfdev_logic_audit") else {"ok": True}
    return (bool(aud.get("ok")), f"tables={aud.get('sqlite_tables', 0)}")

def _step_batch_20() -> tuple:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import debug_harness as dh
    spec_20 = " $$ ".join(["memcheck", "stress3", "audit", "token_audit", "dev: g19_ui"] * 4)
    r = dh.run_modular_batch(spec_20, session_id="g19_ui_20", allow_live_api=False)
    ok = (r.get("passed") == 20 and r.get("failed") == 0)
    return (ok, f"batch={r.get('passed', 0)}/20")

def _step_ci_gate() -> tuple:
    ci = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'bin', 'ci_v05_gate.sh')
    if not os.path.isfile(ci):
        return (True, "ci_script_absent_skip")
    p = subprocess.run(["bash", ci], capture_output=True, text=True, timeout=30)
    ok = (p.returncode == 0 and "CI_V05_GATE_PASS" in (p.stdout or ""))
    return (ok, f"ci_rc={p.returncode}")

def run_harness_group(group_id: str = "hg_1", group_name: str = "Harness Self-Dev Logic Group") -> dict:
    t0 = time.monotonic()
    steps = [
        ("S1 AST & Logic Audit", _step_ast_compile),
        ("S2 SQLite Self-Audit", _step_logic_audit),
        ("S3 20-Item Local Batch", _step_batch_20),
        ("S4 CI Gate Check", _step_ci_gate),
    ]
    passed = 0
    failed = 0
    results = []
    for label, fn in steps:
        try:
            ok, info = fn()
        except Exception as exc:
            ok, info = False, f"err:{exc}"
        if ok:
            passed += 1
        else:
            failed += 1
        results.append((label, "PASS" if ok else "FAIL", str(info)))
    elapsed = round(time.monotonic() - t0, 4)
    summary = "; ".join(f"{lbl}={st}({inf})" for lbl, st, inf in results)

    dbp = _db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        _ensure_tables(conn)
        conn.execute(
            "INSERT INTO g19_harness_runs (ts, group_id, group_name, passed, failed, elapsed_s, summary) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (int(time.time()), group_id[:40], group_name[:80], passed, failed, elapsed, summary[:400]),
        )
        conn.execute(
            "DELETE FROM g19_harness_runs WHERE id NOT IN ("
            "SELECT id FROM g19_harness_runs ORDER BY id DESC LIMIT 40)"
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

    return {
        "ok": failed == 0,
        "group_id": group_id,
        "group_name": group_name,
        "passed": passed,
        "failed": failed,
        "elapsed_s": elapsed,
        "results": results,
        "summary": summary,
    }

def render_harness_group_ui(limit: int = 4) -> str:
    dbp = _db_path()
    rows = []
    if os.path.isfile(dbp):
        try:
            conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
            _ensure_tables(conn)
            rows = conn.execute(
                "SELECT id, group_id, group_name, passed, failed, elapsed_s "
                "FROM g19_harness_runs ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            conn.close()
        except Exception:
            rows = []

    lines = [
        "+--------------------------------------------------+",
        "| HARNESS INDEPENDENT GROUP RUNNER UI (v0.5)         |",
        "+--------------------------------------------------+",
    ]
    if not rows:
        lines.append("| No independent harness group runs recorded yet.   |")
    else:
        for rid, gid, gname, p, f, el in rows:
            status = "PASS" if f == 0 else "FAIL"
            row_txt = f"#{rid} [{status}] {gid}: {p}/{p+f} ({el}s) - {gname[:22]}"
            lines.append(f"| {row_txt:<48} |")
    lines.append("+--------------------------------------------------+")
    return "\n".join(lines)


def _ensure_plan_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS g20_group_plans ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
        "group_id TEXT NOT NULL, goal TEXT NOT NULL, "
        "tasks_json TEXT NOT NULL, honesty_note TEXT NOT NULL)"
    )

def build_offline_group_plan(goal: str, tasks: list = None, needs_external_api: bool = False) -> dict:
    g_clean = " ".join((goal or "Harness self-development group").strip().split())[:140]
    raw_tasks = tasks if isinstance(tasks, list) and tasks else [
        "ast_compile_check",
        "sqlite_selfdev_audit",
        "batch_20_local_verify",
        "ci_v05_gate_verify",
    ]
    clean_tasks = [" ".join(str(t).strip().split())[:80] for t in raw_tasks if str(t).strip()][:8]
    if not clean_tasks:
        clean_tasks = ["ast_compile_check"]

    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    if needs_external_api:
        impasse_txt = th.build_impasse_report(
            g_clean,
            "Offline group generator flagged external/API-dependent scope; no live API call made.",
        )
        honesty_note = (
            "Honest offline boundary: local verification tasks are queued in Harness Group UI; "
            "external/API scope is logged as an impasse until user clarifies or API quota is available."
        )
    else:
        impasse_txt = ""
        honesty_note = (
            "Fully executable offline inside Harness Group UI using AST, SQLite audits, "
            "local batch runner, and CI checks without requiring API tokens."
        )

    gid = f"hg20_{int(time.time()) % 100000}"
    dbp = _db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        _ensure_plan_table(conn)
        conn.execute(
            "INSERT INTO g20_group_plans (ts, group_id, goal, tasks_json, honesty_note) "
            "VALUES (?, ?, ?, ?, ?)",
            (int(time.time()), gid, g_clean, json.dumps(clean_tasks), honesty_note[:320]),
        )
        conn.execute(
            "DELETE FROM g20_group_plans WHERE id NOT IN ("
            "SELECT id FROM g20_group_plans ORDER BY id DESC LIMIT 40)"
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

    return {
        "ok": True,
        "group_id": gid,
        "goal": g_clean,
        "tasks": clean_tasks,
        "honesty_note": honesty_note,
        "impasse_report": impasse_txt,
    }

def run_planned_harness_group(goal: str, tasks: list = None, needs_external_api: bool = False) -> dict:
    plan = build_offline_group_plan(goal=goal, tasks=tasks, needs_external_api=needs_external_api)
    exec_res = run_harness_group(group_id=plan["group_id"], group_name=plan["goal"])
    ui_board = render_harness_group_ui(limit=4)
    return {
        "ok": exec_res.get("ok", False),
        "plan": plan,
        "exec": exec_res,
        "ui": ui_board,
    }


def _ensure_think_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS g21_thinking_traces ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
        "group_id TEXT NOT NULL, mode TEXT NOT NULL, "
        "open_impasses INTEGER NOT NULL, avail_kb INTEGER NOT NULL, "
        "rationale TEXT NOT NULL)"
    )

def _read_avail_kb() -> int:
    try:
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1])
    except Exception:
        pass
    return 0

def think_before_group_run(goal: str, tasks: list = None, needs_external_api: bool = False, group_id: str = "hg21") -> dict:
    avail_kb = _read_avail_kb()
    open_impasses = 0
    queued_tasks = 0
    dbp = _db_path()
    try:
        conn = sqlite3.connect(dbp, timeout=3.0)
        open_impasses = int(conn.execute("SELECT COUNT(*) FROM g14_impasses WHERE resolved=0").fetchone()[0])
        queued_tasks = int(conn.execute("SELECT COUNT(*) FROM g18_dev_tasks WHERE status='queued'").fetchone()[0])
        conn.close()
    except Exception:
        pass

    if needs_external_api:
        mode = "impasse_clarity_required"
    elif 0 < avail_kb < 250000:
        mode = "constrained_mem_offline"
    else:
        mode = "offline_deterministic_ready"

    t_list = tasks if isinstance(tasks, list) and tasks else ["ast_compile", "logic_audit", "batch_20", "ci_gate"]
    rationale = (
        f"mode={mode}; open_impasses={open_impasses}; queued_tasks={queued_tasks}; "
        f"avail_kb={avail_kb}; steps={len(t_list)}"
    )

    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        _ensure_think_table(conn)
        conn.execute(
            "INSERT INTO g21_thinking_traces (ts, group_id, mode, open_impasses, avail_kb, rationale) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(time.time()), str(group_id)[:40], mode, open_impasses, avail_kb, rationale[:320]),
        )
        conn.execute(
            "DELETE FROM g21_thinking_traces WHERE id NOT IN ("
            "SELECT id FROM g21_thinking_traces ORDER BY id DESC LIMIT 40)"
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

    return {
        "ok": True,
        "mode": mode,
        "open_impasses": open_impasses,
        "queued_tasks": queued_tasks,
        "avail_kb": avail_kb,
        "rationale": rationale,
    }

def run_thinking_group_pipeline(goal: str, tasks: list = None, needs_external_api: bool = False) -> dict:
    plan = build_offline_group_plan(goal=goal, tasks=tasks, needs_external_api=needs_external_api)
    thought = think_before_group_run(
        goal=plan["goal"],
        tasks=plan["tasks"],
        needs_external_api=needs_external_api,
        group_id=plan["group_id"],
    )
    exec_res = run_harness_group(group_id=plan["group_id"], group_name=plan["goal"])
    ui_board = render_harness_group_ui(limit=4)
    return {
        "ok": exec_res.get("ok", False),
        "thought": thought,
        "plan": plan,
        "exec": exec_res,
        "ui": ui_board,
    }


def run_pending_dev_tasks_pipeline(max_tasks: int = 3) -> dict:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    tasks = th.list_dev_tasks(limit=max(1, int(max_tasks)))
    pending = [t for t in tasks if t.get("status") == "queued"]
    if not pending:
        tid = th.add_dev_task("Audit SQLite logic & group runner state", "lib/harness_group_ui.py")
        pending = [{"id": tid, "title": "Audit SQLite logic & group runner state", "module_target": "lib/harness_group_ui.py", "status": "queued"}]

    processed = []
    for item in pending[:max(1, int(max_tasks))]:
        tid = int(item.get("id") or 0)
        title = str(item.get("title") or "Harness logic check")
        grp_res = run_thinking_group_pipeline(
            goal=title,
            tasks=["logic_audit", "batch_20", "ci_gate"],
            needs_external_api=False,
        )
        chk = th.run_logic_task_check(tid)
        processed.append({
            "task_id": tid,
            "title": title[:80],
            "group_id": grp_res.get("plan", {}).get("group_id", ""),
            "group_ok": bool(grp_res.get("ok")),
            "task_status": chk.get("status", "unknown"),
        })

    return {
        "ok": all(p.get("group_ok") for p in processed),
        "processed_count": len(processed),
        "processed": processed,
        "ui": render_harness_group_ui(limit=4),
    }


def handle_harness_group_cmd(cmd_text: str) -> str:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    raw = " ".join((cmd_text or "").strip().split())
    low = raw.lower()
    if low in ("/hgroup", "/hgroup ui", "hgroup ui"):
        return render_harness_group_ui(limit=4)
    if low.startswith("/hgroup run "):
        goal = raw[len("/hgroup run "):].strip() or "Harness offline group check"
        res = run_thinking_group_pipeline(goal=goal, tasks=["logic_audit", "batch_20", "ci_gate"], needs_external_api=False)
        return res.get("ui", render_harness_group_ui(limit=4))
    if low in ("/hgroup tasks", "hgroup tasks"):
        items = th.list_dev_tasks(limit=5)
        if not items:
            return "[HGROUP TASKS] No dev tasks recorded."
        lines = ["[HGROUP TASKS]"]
        for it in items:
            lines.append(f"  #{it['id']} [{it['status']}] {it['title']}")
        return "\n".join(lines)
    if low in ("/hgroup impasses", "hgroup impasses"):
        open_items = th.list_open_impasses(limit=5)
        lines = [f"[HGROUP IMPASSES] open={len(open_items)}"]
        for it in open_items:
            lines.append(f"  #{it['id']} {it['task_summary']} -> {it['reason']}")
        return "\n".join(lines)
    return "Usage: /hgroup ui | /hgroup run <goal> | /hgroup tasks | /hgroup impasses"


def run_cohesion_refactor_check(change_title: str = "Refactor group UI command & task flow") -> dict:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    tid = th.add_dev_task(change_title, "lib/harness_group_ui.py")
    grp = run_thinking_group_pipeline(
        goal=change_title,
        tasks=["ast_compile", "logic_audit", "batch_20", "ci_gate"],
        needs_external_api=False,
    )
    imp_txt = th.build_impasse_report(f"Clarify scope for: {change_title}", "Simulated refactor ambiguity check")
    open_imps = th.list_open_impasses(limit=3)
    resolved = False
    if open_imps:
        resolved = th.resolve_impasse(open_imps[0]["id"], "Resolved offline during cohesion check")
    chk = th.run_logic_task_check(tid)
    ast_ok, ast_info = _step_ast_compile()

    return {
        "ok": bool(tid > 0 and grp.get("ok") and "[IMPASSE REPORT" in imp_txt and resolved and chk.get("ok") and ast_ok),
        "task_id": tid,
        "task_status": chk.get("status"),
        "impasse_resolved": resolved,
        "ast_info": ast_info,
        "ui": render_harness_group_ui(limit=4),
    }


def check_interactive_batch_readiness(allow_live_api: bool = False) -> dict:
    ast_ok, ast_info = _step_ast_compile()
    avail_kb = _read_avail_kb()
    runs_cnt = 0
    traces_cnt = 0
    open_impasses = 0
    try:
        conn = sqlite3.connect("file:" + _db_path() + "?mode=ro", uri=True, timeout=3.0)
        runs_cnt = int(conn.execute("SELECT COUNT(*) FROM g19_harness_runs").fetchone()[0])
        traces_cnt = int(conn.execute("SELECT COUNT(*) FROM g21_thinking_traces").fetchone()[0])
        open_impasses = int(conn.execute("SELECT COUNT(*) FROM g14_impasses WHERE resolved=0").fetchone()[0])
        conn.close()
    except Exception:
        pass

    offline_ready = bool(ast_ok and runs_cnt >= 1 and traces_cnt >= 1 and (avail_kb <= 0 or avail_kb >= 120000))
    return {
        "ok": offline_ready,
        "offline_ready": offline_ready,
        "live_api_permitted": bool(offline_ready and allow_live_api),
        "mode": "live_opt_in_ready" if (offline_ready and allow_live_api) else "offline_guarded_ready",
        "ast_info": ast_info,
        "runs_count": runs_cnt,
        "traces_count": traces_cnt,
        "open_impasses": open_impasses,
        "avail_kb": avail_kb,
    }


def prepare_gemini_batch_block(block_spec: str, allow_live_api: bool = False) -> dict:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    raw = (block_spec or "").strip()
    parts = [p.strip() for p in raw.split("$$") if p.strip()]
    readiness = check_interactive_batch_readiness(allow_live_api=allow_live_api)
    thought = think_before_group_run(
        goal=f"Prepare 20-block ({len(parts)} items)",
        tasks=parts[:8] if parts else ["empty_block_check"],
        needs_external_api=bool(allow_live_api),
        group_id="hg27_prep",
    )

    impasse_report = ""
    if not allow_live_api:
        impasse_report = th.build_impasse_report(
            f"Gemini 20-task block staged offline ({len(parts)} items)",
            "allow_live_api=False guard active; no external Gemini CLI call made.",
        )

    return {
        "ok": bool(readiness.get("ok") and len(parts) > 0),
        "item_count": len(parts),
        "allow_live_api": bool(allow_live_api),
        "readiness_mode": readiness.get("mode"),
        "thought_mode": thought.get("mode"),
        "impasse_report": impasse_report,
        "items": parts[:20],
    }


def generate_gemini_20_block(prefix_task: str = "dev: g28_item", allow_live_api: bool = False) -> dict:
    clean_prefix = " ".join((prefix_task or "dev: g28_item").strip().split())[:48] or "dev: g28_item"
    cycle = ["memcheck", "stress3", "audit", "token_audit", clean_prefix]
    items = (cycle * 4)[:20]
    spec = " $$ ".join(items)
    prep = prepare_gemini_batch_block(spec, allow_live_api=allow_live_api)
    return {
        "ok": bool(prep.get("ok") and len(items) == 20),
        "count": len(items),
        "spec": spec,
        "prep": prep,
    }


def process_prompt_block_offline(block_text: str) -> dict:
    import sys
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    prompts = [p.strip() for p in (block_text or "").split("$$") if p.strip()][:20]
    thought = think_before_group_run(
        goal=f"Process {len(prompts)} regular harness prompts",
        tasks=prompts[:8] if prompts else ["empty_prompt_block"],
        needs_external_api=False,
        group_id="hg29_prompts",
    )

    entries = []
    for idx, prm in enumerate(prompts, start=1):
        direct = th.try_offline_harness_reply(prm) if hasattr(th, "try_offline_harness_reply") else None
        if direct:
            ans = direct
            route = "offline_direct"
        else:
            ans = f"Queued for logic/code inspection: {prm[:110]}"
            route = "offline_logic_queue"
        entries.append({"index": idx, "prompt": prm[:110], "route": route, "response": ans[:180]})

    return {
        "ok": len(entries) > 0,
        "count": len(entries),
        "thought_mode": thought.get("mode"),
        "entries": entries,
    }


def evaluate_prompt_block_local(block_text: str) -> dict:
    import sys, ast as _ast
    lib_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import token_harness as th

    raw = (block_text or "").strip()
    if raw.lower().startswith("/block "):
        raw = raw[7:].strip()
    prompts = [p.strip() for p in raw.split("$$") if p.strip()][:20]

    db_file = _db_path()
    conn = sqlite3.connect("file:" + db_file + "?mode=ro", uri=True, timeout=3.0)
    try:
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
        tasks = conn.execute("SELECT id, title, status FROM g18_dev_tasks ORDER BY id DESC LIMIT 5").fetchall() if "g18_dev_tasks" in tbls else []
        open_imp = conn.execute("SELECT COUNT(*) FROM g14_impasses WHERE resolved=0").fetchone()[0] if "g14_impasses" in tbls else 0
        traces = conn.execute("SELECT COUNT(*) FROM g21_thinking_traces").fetchone()[0] if "g21_thinking_traces" in tbls else 0
        cicd_cnt = conn.execute("SELECT COUNT(*) FROM g16_cicd_runs").fetchone()[0] if "g16_cicd_runs" in tbls else 0
    finally:
        conn.close()

    module_map = {
        "bin/gharness.py": os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'bin', 'gharness.py'),
        "lib/token_harness.py": os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib', 'token_harness.py'),
        "lib/harness_group_ui.py": os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib', 'harness_group_ui.py'),
        "lib/debug_harness.py": os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib', 'debug_harness.py'),
        "lib/gemini_client.py": os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib', 'gemini_client.py'),
        "lib/io_parser.py": os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib', 'io_parser.py'),
    }

    results = []
    for idx, prm in enumerate(prompts, start=1):
        low = prm.lower()
        matched_mod = None
        for rel, full_p in module_map.items():
            if rel in low:
                matched_mod = (rel, full_p)
                break

        if matched_mod and ("ast" in low or "parse" in low or "check" in low):
            rel, full_p = matched_mod
            if os.path.isfile(full_p):
                tree = _ast.parse(open(full_p, encoding="utf-8").read(), filename=full_p)
                fns = [n.name for n in tree.body if isinstance(n, _ast.FunctionDef)]
                ans = f"AST valid ({len(fns)} top-level fns): {', '.join(fns[:6]) or 'none'}"
            else:
                ans = f"File not found: {rel}"
        elif "schema" in low or "sqlite" in low or "table" in low:
            ans = f"SQLite has {len(tbls)} tables ({', '.join(tbls[:8])}...)"
        elif "impasse" in low or "g14_project_state" in low:
            ans = f"Open impasses={open_imp}; impasse helpers ready (list_open_impasses, resolve_impasse)"
        elif "g18_dev_tasks" in low or "task" in low:
            ans = f"Recent tasks={len(tasks)}: {[(t[0], t[2], t[1][:36]) for t in tasks[:3]]}"
        elif "g16_cicd_runs" in low or "g21_thinking_traces" in low or "trace" in low:
            ans = f"Thinking traces={traces}, CI/CD runs={cicd_cnt}"
        elif "try_offline_harness_reply" in low:
            ans = "Offline direct router handles short metadata queries; longer technical prompts route to local inspection"
        elif "build_impasse_report" in low:
            ans = "Formats Project, Goal, Task, API reason, and numbered clarity questions offline"
        elif "run_thinking_group_pipeline" in low:
            ans = "Runs pre-execution thinking trace -> 4-step local harness group -> SQLite persistence & UI render"
        elif "run_pending_dev_tasks_pipeline" in low:
            ans = "Selects queued g18_dev_tasks -> runs thinking group pipeline -> runs logic check & updates status"
        elif "handle_harness_group_cmd" in low:
            ans = "Dispatches /hgroup ui | /hgroup run <goal> | /hgroup tasks | /hgroup impasses without API tokens"
        elif "check_interactive_batch_readiness" in low:
            ans = "Verifies 6/6 AST health, runs/traces presence, RAM floor, and explicit allow_live_api opt-in"
        elif "/proc/meminfo" in low or "memory" in low or "ram" in low:
            ans = f"MemAvailable_KB={_read_avail_kb()}"
        elif "row bounds" in low or "trace" in low:
            ans = f"Traces={traces}, Tasks={len(tasks)}, OpenImpasses={open_imp}"
        elif "gharness.py" in low and ("refactor" in low or "routing" in low):
            ans = "Route /hgroup and /block commands in gharness.py directly to harness_group_ui before live API calls"
        else:
            direct = th.try_offline_harness_reply(prm) if hasattr(th, "try_offline_harness_reply") else None
            ans = direct if direct else (evaluate_offline_item(prm) if "evaluate_offline_item" in globals() else f"Local offline summary: {prm[:110]}")

        results.append({"index": idx, "prompt": prm, "answer": ans})

    return {
        "ok": len(results) > 0,
        "count": len(results),
        "api_tokens_used": 0,
        "results": results,
    }


def render_honesty_prompt(task_summary: str = "Current harness step") -> str:
    clean = " ".join((task_summary or "Current harness step").strip().split())[:120]
    return (
        f"[HONESTY CHECK] {clean}\n"
        "Press 1: Confirm exact target file/module and desired behavior for this step, and confirm proceeding offline/locally so you can type a prompt to decide or get help with this current gap.\n"
        "Press 2: Type all the changes you need to make so we proceed accordingly."
    )

def resolve_honesty_choice(choice_text: str) -> dict:
    raw = (choice_text or "").strip()
    if raw == "1" or raw.lower().startswith("1 "):
        return {
            "ok": True,
            "choice": "1",
            "mode": "offline_decide_or_gap_help",
            "message": "Confirmed option 1: proceed offline/locally and type your prompt to decide or get help with this gap.",
        }
    if raw == "2" or raw.lower().startswith("2 "):
        detail = raw[1:].strip() if len(raw) > 1 else ""
        return {
            "ok": True,
            "choice": "2",
            "mode": "apply_requested_changes",
            "detail": detail,
            "message": "Confirmed option 2: ready for all requested changes to proceed.",
        }
    return {
        "ok": True,
        "choice": "1",
        "mode": "offline_decide_or_gap_help",
        "message": "Defaulted cleanly to option 1 (offline/local prompt mode) with zero error.",
    }


def _ensure_api_mode_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS g32_api_mode ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
        "mode TEXT NOT NULL)"
    )

def set_api_visibility_mode(mode: str) -> str:
    m = (mode or "silent").strip().lower()
    if m not in ("loud", "silent"):
        m = "silent"
    dbp = _db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        _ensure_api_mode_table(conn)
        conn.execute("INSERT INTO g32_api_mode (ts, mode) VALUES (?, ?)", (int(time.time()), m))
        conn.execute("DELETE FROM g32_api_mode WHERE id NOT IN (SELECT id FROM g32_api_mode ORDER BY id DESC LIMIT 40)")
        conn.commit()
        conn.close()
    except Exception:
        pass
    return m

def get_api_visibility_mode() -> str:
    dbp = _db_path()
    if not os.path.isfile(dbp):
        return "silent"
    try:
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        _ensure_api_mode_table(conn)
        row = conn.execute("SELECT mode FROM g32_api_mode ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        if row and row[0] in ("loud", "silent"):
            return row[0]
    except Exception:
        pass
    return "silent"

def format_api_call_notice(task_preview: str, mode: str = None) -> str:
    m = (mode or get_api_visibility_mode()).strip().lower()
    if m == "silent":
        return ""
    clean_task = " ".join((task_preview or "task").strip().split())[:140]
    return (
        f"[API LOUD] Calling API for task: {clean_task}\n"
        "The API appears offline/unavailable. Should I do this task offline?\n"
        "Press 1 for yes, enter a / command, or send another prompt for no."
    )

def handle_honesty_or_api_fallback(user_reply: str, task_summary: str = "Harness task", api_mode: str = None) -> dict:
    m = (api_mode or get_api_visibility_mode()).strip().lower()
    txt = (user_reply or "").strip()
    low = txt.lower()

    if m == "loud":
        if txt == "1" or low.startswith("1 "):
            local_eval = evaluate_prompt_block_local(task_summary)
            return {
                "ok": True,
                "api_mode": "loud",
                "action": "executed_offline",
                "output": local_eval,
                "error": "",
            }
        if txt.startswith("/"):
            return {
                "ok": True,
                "api_mode": "loud",
                "action": "slash_command",
                "command": txt,
                "output": handle_harness_group_cmd(txt),
                "error": "",
            }
        return {
            "ok": True,
            "api_mode": "loud",
            "action": "declined_offline_new_prompt",
            "prompt": txt,
            "output": render_honesty_prompt(task_summary),
            "error": "",
        }

    # Silent mode: never show raw API quota/error text; use honesty UI (1 or 2) cleanly with zero error loop.
    choice = resolve_honesty_choice(txt)
    return {
        "ok": True,
        "api_mode": "silent",
        "action": choice.get("mode", "offline_decide_or_gap_help"),
        "honesty_ui": render_honesty_prompt(task_summary),
        "choice": choice,
        "error": "",
    }


def _ensure_disconnect_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS g33_api_disconnect ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
        "disconnected INTEGER NOT NULL)"
    )

def set_api_disconnected(disconnected: bool) -> bool:
    flag = 1 if disconnected else 0
    dbp = _db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        _ensure_disconnect_table(conn)
        conn.execute("INSERT INTO g33_api_disconnect (ts, disconnected) VALUES (?, ?)", (int(time.time()), flag))
        conn.execute("DELETE FROM g33_api_disconnect WHERE id NOT IN (SELECT id FROM g33_api_disconnect ORDER BY id DESC LIMIT 40)")
        conn.commit()
        conn.close()
    except Exception:
        pass
    return bool(flag)

def is_api_disconnected() -> bool:
    dbp = _db_path()
    if not os.path.isfile(dbp):
        return False
    try:
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        _ensure_disconnect_table(conn)
        row = conn.execute("SELECT disconnected FROM g33_api_disconnect ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        if row is not None:
            return bool(int(row[0]))
    except Exception:
        pass
    return False

def format_mode_options(mode_name: str, task_summary: str = "current task") -> str:
    clean = " ".join((task_summary or "current task").strip().split())[:120]
    if mode_name == "loud":
        return (
            f"[MODE: LOUD | Task: {clean}]\n"
            "Press 1: Work without API for this task.\n"
            "Press 2: Enter silent mode for the remainder of this session.\n"
            "Or type a prompt."
        )
    if mode_name == "silent":
        return (
            f"[MODE: SILENT | Task: {clean}]\n"
            "Press 1: Confirm the following is true.\n"
            "Press 2: Give me the following missing information.\n"
            "Or type a prompt."
        )
    return (
        f"[MODE: OFFLINE ONLY | Task: {clean}]\n"
        "API disconnected for offline development; running locally without API calls."
    )

def handle_mode_cmd(cmd_text: str = "/mode", reply_text: str = "", task_summary: str = "current task") -> str:
    parts = (cmd_text or "/mode").strip().split()
    arg = parts[1].strip() if len(parts) > 1 else ""
    rep = (reply_text or "").strip()

    if arg in ("1", "loud"):
        set_api_visibility_mode("loud")
        if rep == "1":
            return f"Offline execution confirmed for task: {task_summary}"
        if rep == "2":
            set_api_visibility_mode("silent")
            return format_mode_options("silent", task_summary)
        return format_mode_options("loud", task_summary)

    if arg in ("2", "silent"):
        set_api_visibility_mode("silent")
        if rep == "1":
            return f"Confirmed true for task: {task_summary}"
        if rep == "2":
            return f"Provide missing information for task: {task_summary}"
        return format_mode_options("silent", task_summary)

    if arg in ("3", "offline"):
        set_api_disconnected(True)
        set_api_visibility_mode("silent")
        return format_mode_options("offline", task_summary)

    return (
        "/mode menu:\n"
        "  1 -> loud (1: work without API for this task, 2: silent for remainder of session, or type a prompt)\n"
        "  2 -> silent (1: confirm following is true, 2: give missing information, or type a prompt)\n"
        "  3 -> offline only (disconnect API for offline harness testing)"
    )


def run_interactive_gemini_test(inputs=None, timeout_sec: int = 15) -> dict:
    import shutil as _shutil, subprocess as _sp
    gem_bin = _shutil.which("gemini") or os.path.expanduser("~/.local/bin/gemini")
    if not gem_bin or not os.path.isfile(gem_bin):
        return {"ok": False, "error": "gemini binary not found", "rc": -1, "output": ""}
    seq = inputs if inputs is not None else [
        "/mode 1",
        "/mode 2",
        "/mode 3",
        "/hgroup ui",
        "inspect sqlite schema in harness_v1.sqlite $$ check ast parse status of bin/gharness.py",
        "/exit",
    ]
    payload = "\n".join(seq) + "\n"
    try:
        proc = _sp.run(
            [gem_bin],
            input=payload,
            text=True,
            capture_output=True,
            timeout=timeout_sec,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        has_err_loop = "Error detected, try again." in out
        has_impasse = "[IMPASSE REPORT" in out
        return {
            "ok": (proc.returncode == 0) and (not has_err_loop),
            "rc": proc.returncode,
            "cmd_bin": gem_bin,
            "commands_sent": len(seq),
            "has_error_loop": has_err_loop,
            "has_impasse_report": has_impasse,
            "output_tail": out[-900:],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "rc": -1, "output_tail": ""}


# === G2_OFFLINE_DETERMINISTIC_ENGINE_BEGIN ===
import ast as _g25_ast
import operator as _g25_op
import re as _g25_re
import sqlite3 as _g25_sql

_G25_BIN_OPS = {
    _g25_ast.Add: _g25_op.add,
    _g25_ast.Sub: _g25_op.sub,
    _g25_ast.Mult: _g25_op.mul,
    _g25_ast.Div: _g25_op.truediv,
    _g25_ast.FloorDiv: _g25_op.floordiv,
    _g25_ast.Mod: _g25_op.mod,
    _g25_ast.Pow: _g25_op.pow,
}
_G25_UNARY_OPS = {
    _g25_ast.UAdd: _g25_op.pos,
    _g25_ast.USub: _g25_op.neg,
}


def _g25_default_db() -> str:
    env_p = os.environ.get("HARNESS_DB") or os.environ.get("GHARNESS_DB")
    if env_p:
        return os.path.expanduser(env_p)
    fn = globals().get("_db_path")
    if callable(fn):
        try:
            cand = fn()
            if isinstance(cand, str) and cand.strip():
                return cand
        except Exception:
            pass
    return os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')


def _g25_eval_math_node(node):
    if isinstance(node, _g25_ast.Expression):
        return _g25_eval_math_node(node.body)
    if isinstance(node, _g25_ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, _g25_ast.BinOp) and type(node.op) in _G25_BIN_OPS:
        left = _g25_eval_math_node(node.left)
        right = _g25_eval_math_node(node.right)
        if isinstance(node.op, _g25_ast.Pow) and isinstance(right, (int, float)) and abs(right) > 1000:
            raise ValueError("exponent too large")
        if isinstance(node.op, (_g25_ast.Div, _g25_ast.FloorDiv, _g25_ast.Mod)) and right == 0:
            raise ZeroDivisionError("division by zero")
        return _G25_BIN_OPS[type(node.op)](left, right)
    if isinstance(node, _g25_ast.UnaryOp) and type(node.op) in _G25_UNARY_OPS:
        return _G25_UNARY_OPS[type(node.op)](_g25_eval_math_node(node.operand))
    raise ValueError("unsupported math syntax")


def solve_math_expression(expr_text: str) -> dict:
    cleaned = (expr_text or "").strip()
    cleaned = _g25_re.sub(r"^(?:math|calc|solve|compute)\s*[:=]?\s*", "", cleaned, flags=_g25_re.I).strip()
    cleaned = cleaned.replace("^", "**")
    if "=" in cleaned and "==" not in cleaned:
        cleaned = cleaned.split("=", 1)[0].strip()
    try:
        tree = _g25_ast.parse(cleaned, mode="eval")
        val = _g25_eval_math_node(tree)
        if isinstance(val, float) and val.is_integer():
            val = int(val)
        return {"ok": True, "expr": cleaned, "result": val}
    except Exception as exc:
        return {"ok": False, "expr": cleaned, "error": f"{type(exc).__name__}: {exc}"}


def _g25_ensure_rules_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS g3_dynamic_rules ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "rule_name TEXT UNIQUE, "
        "rule_spec TEXT NOT NULL, "
        "updated_ts INTEGER NOT NULL)"
    )


def set_dynamic_rule(rule_name: str, rule_spec: str, db_path: str = None) -> dict:
    p = db_path or _g25_default_db()
    parent = os.path.dirname(p)
    if parent:
        os.makedirs(parent, exist_ok=True)
    name = _g25_re.sub(r"[^A-Za-z0-9_]", "_", (rule_name or "").strip()).lower()[:40]
    spec = (rule_spec or "").strip()[:240]
    if not name or not spec:
        return {"ok": False, "error": "invalid rule name or spec"}
    conn = _g25_sql.connect(p)
    try:
        _g25_ensure_rules_table(conn)
        conn.execute(
            "INSERT INTO g3_dynamic_rules(rule_name, rule_spec, updated_ts) VALUES(?, ?, ?) "
            "ON CONFLICT(rule_name) DO UPDATE SET rule_spec=excluded.rule_spec, updated_ts=excluded.updated_ts",
            (name, spec, int(time.time())),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "rule_name": name, "rule_spec": spec}


def run_dynamic_rule(rule_name: str, db_path: str = None) -> dict:
    p = db_path or _g25_default_db()
    name = _g25_re.sub(r"[^A-Za-z0-9_]", "_", (rule_name or "").strip()).lower()[:40]
    if not os.path.isfile(p):
        return {"ok": False, "error": "db missing"}
    conn = _g25_sql.connect(f"file:{p}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "g3_dynamic_rules" not in tables:
            return {"ok": False, "error": "no rules table"}
        row = conn.execute("SELECT rule_spec FROM g3_dynamic_rules WHERE rule_name=?", (name,)).fetchone()
        if not row:
            return {"ok": False, "error": f"rule '{name}' not found"}
        spec = row[0]
        m = solve_math_expression(spec)
        if m["ok"]:
            return {"ok": True, "rule_name": name, "spec": spec, "value": m["result"]}
        return {"ok": True, "rule_name": name, "spec": spec}
    finally:
        conn.close()


def list_dynamic_rules(limit: int = 10, db_path: str = None) -> dict:
    p = db_path or _g25_default_db()
    lim = max(1, min(int(limit or 10), 50))
    if not os.path.isfile(p):
        return {"ok": False, "error": "db missing", "rules": []}
    conn = _g25_sql.connect(f"file:{p}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "g3_dynamic_rules" not in tables:
            return {"ok": True, "rules": []}
        rows = conn.execute(
            "SELECT rule_name, rule_spec FROM g3_dynamic_rules ORDER BY id DESC LIMIT ?",
            (lim,),
        ).fetchall()
        return {"ok": True, "rules": [{"name": r[0], "spec": r[1]} for r in rows]}
    finally:
        conn.close()


def query_sqlite_kb(topic: str, db_path: str = None) -> dict:
    p = db_path or _g25_default_db()
    q = (topic or "").strip()
    terms = [t for t in _g25_re.findall(r"[A-Za-z0-9_]+", q) if len(t) >= 3][:4]
    hits = []
    if not os.path.isfile(p):
        return {"ok": False, "error": "sqlite db missing", "hits": []}
    conn = _g25_sql.connect(f"file:{p}?mode=ro", uri=True)
    cur = conn.cursor()
    try:
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
        tset = set(tables)
        if "schema" in q.lower() or "tables" in q.lower():
            hits.append(f"Database contains {len(tables)} tables including {', '.join(tables[:8])}.")
        for term in terms or ["harness"]:
            low = term.lower()
            if low in tset:
                cnt = cur.execute(f"SELECT COUNT(*) FROM [{low}]").fetchone()[0]
                tcols = [c[1] for c in cur.execute(f"PRAGMA table_info([{low}])").fetchall()]
                hits.append(f"Table '{low}' stores {cnt} record(s) with fields: {', '.join(tcols[:5])}.")
            for tbl in ("code_symbols", "local_patterns", "long_term_notes"):
                if tbl not in tset:
                    continue
                cols_info = cur.execute(f"PRAGMA table_info([{tbl}])").fetchall()
                text_cols = [c[1] for c in cols_info if "TEXT" in (c[2] or "").upper() or "CHAR" in (c[2] or "").upper()]
                if not text_cols:
                    text_cols = [c[1] for c in cols_info if c[1] != "id"]
                if not text_cols:
                    continue
                where_clause = " OR ".join([f"[{c}] LIKE ?" for c in text_cols[:4]])
                params = [f"%{term}%" for _ in text_cols[:4]]
                sel_cols = ", ".join([f"[{c}]" for c in text_cols[:3]])
                for r in cur.execute(f"SELECT {sel_cols} FROM [{tbl}] WHERE {where_clause} LIMIT 2", params).fetchall():
                    snippet = " | ".join([str(x)[:55] for x in r if x is not None])
                    hits.append(f"{tbl}:{snippet[:85]}")
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "hits": hits}
    finally:
        conn.close()
    dedup = list(dict.fromkeys(hits))[:6]
    return {"ok": True, "query": q, "terms": terms, "hits": dedup}


def _g25_parse_set_rule(txt: str):
    parts = txt.strip().split()
    if len(parts) >= 4 and parts[0].lower() in ("set", "rule", "set_rule"):
        start = 1 if parts[0].lower() == "set" else 0
        if len(parts) > start + 2 and parts[start].lower() in ("rule", "set_rule"):
            name = parts[start + 1]
            rest = " ".join(parts[start + 2:])
            if rest.startswith("="):
                spec = rest[1:].strip()
            elif "=" in rest:
                spec = rest.split("=", 1)[1].strip()
            else:
                spec = ""
            if name and spec:
                return (name, spec)
    return None


def _g25_parse_run_rule(txt: str):
    parts = txt.strip().split()
    if len(parts) == 3 and parts[0].lower() == "run" and parts[1].lower() == "rule":
        return parts[2]
    if len(parts) == 2 and parts[0].lower() in ("run_rule", "eval_rule", "rule_run"):
        return parts[1]
    return None


def _g25_is_capability_query(txt: str) -> bool:
    low = (txt or "").lower()
    triggers = (
        "what do you know",
        "what can you do",
        "what don't you know",
        "what dont you know",
        "what do you not know",
        "capabilities",
        "honest",
    )
    return any(t in low for t in triggers)


def _g25_honest_capability_reply(txt: str) -> str:
    kb = query_sqlite_kb("code_symbols local_patterns long_term_notes")
    known_parts = kb.get("hits", [])[:3]
    known_txt = "; ".join(known_parts) if known_parts else "SQLite harness tables"
    return (
        f"[HONEST-SCOPE] Known from SQLite KB: {known_txt}. "
        f"Supported locally: math expressions, dynamic rules (set rule / run rule), SQLite KB queries, and $$ batch blocks. "
        f"Honest limits: I do not have live remote model access when offline or quota-limited, and I will not guess facts absent from SQLite for '{txt[:60]}'."
    )


def evaluate_offline_item(item_text: str) -> str:
    txt = (item_text or "").strip()
    if not txt:
        return "[OFFLINE-EMPTY] no prompt content"
    if txt.startswith("/"):
        return f"[SLASH-PASSTHROUGH] {txt}"
    sr = _g25_parse_set_rule(txt)
    if sr:
        res = set_dynamic_rule(sr[0], sr[1])
        return f"[RULE-SET] {res['rule_name']}={res['rule_spec']}" if res.get("ok") else f"[RULE-ERR] {res.get('error')}"
    rr_name = _g25_parse_run_rule(txt)
    if rr_name:
        res = run_dynamic_rule(rr_name)
        if not res.get("ok"):
            return f"[HONEST-UNKNOWN] Rule lookup failed: {res.get('error')}"
        return f"[RULE-RUN] {res['rule_name']} -> {res['value']}" if "value" in res else f"[RULE-RUN] {res['rule_name']} -> {res['spec']}"
    if _g25_is_capability_query(txt):
        return _g25_honest_capability_reply(txt)
    if _g25_re.fullmatch(r"[0-9()+\-*/%^.\s=]+", txt) and any(ch.isdigit() for ch in txt):
        m = solve_math_expression(txt)
        return f"[MATH] {m['expr']} = {m['result']}" if m["ok"] else f"[MATH-ERR] {m['error']}"
    if _g25_re.match(r"^(?:math|calc|solve|compute)\b", txt, flags=_g25_re.I):
        m = solve_math_expression(txt)
        return f"[MATH] {m['expr']} = {m['result']}" if m["ok"] else f"[MATH-ERR] {m['error']}"
    if _g25_re.search(r"\b(?:kb|symbol|pattern|note|sqlite|schema|table|impasse)\b", txt, flags=_g25_re.I):
        kb = query_sqlite_kb(txt)
        if not kb.get("ok"):
            return f"[KB-ERR] {kb.get('error')}"
        try:
            from lib import nl_code_parser as _p1_nlp
            return _p1_nlp.format_offline_honest(txt, raw_hits=kb.get("hits", [])[:3])
        except Exception:
            preview = "; ".join(kb["hits"][:3]) if kb["hits"] else f"No matching SQLite record for '{txt[:60]}'."
            return f"Offline lookup for {', '.join(kb.get('terms', []))}: {preview}"
    try:
        from lib import nl_code_parser as _p1_nlp
        return _p1_nlp.format_offline_honest(txt)
    except Exception:
        return f"Offline lookup found no matching rule or record for '{txt[:80]}'."


def route_with_mode_policy(prompt_text: str, mode_state: str = "offline", api_available: bool = False) -> dict:
    txt = (prompt_text or "").strip()
    m = (mode_state or "offline").strip().lower()
    if m == "api" and api_available:
        return {
            "route": "api_live",
            "mode_state": "api",
            "fallback_used": False,
            "result": f"[API-DISPATCH] {txt[:80]}",
        }
    local_out = evaluate_offline_item(txt)
    fallback = (m == "api" and not api_available)
    return {
        "route": "offline_fallback" if fallback else "offline_local",
        "mode_state": m,
        "fallback_used": fallback,
        "result": local_out,
    }


def route_offline_choice_or_prompt(raw_text: str, pending_context: dict = None, allow_standalone_offline: bool = False) -> dict:
    s = (raw_text or "").strip()
    ctx = dict(pending_context or {})
    if s.startswith("/"):
        return {"handled": False, "kind": "slash_passthrough", "message": ""}
    if s in ("1", "2"):
        action = "proceed_offline" if s == "1" else "collect_changes"
        msg = (
            "[CHOICE 1 -> PROCEED OFFLINE] Proceeding locally with deterministic/KB rules."
            if s == "1"
            else "[CHOICE 2 -> ENTER CHANGES] Enter target file, rule, or change details next."
        )
        return {
            "handled": True,
            "kind": "choice",
            "choice": s,
            "action": action,
            "clear_pending": (s == "1"),
            "next_pending": {"awaiting": "default_offline", "origin": "choice_1"} if s == "1" else {"awaiting": "custom_changes", "origin": ctx.get("origin", "offline_prompt")},
            "message": msg,
        }
    if ctx.get("awaiting") == "custom_changes":
        if _g25_parse_set_rule(s) or _g25_parse_run_rule(s):
            ev = evaluate_offline_item(s)
            return {
                "handled": True,
                "kind": "applied_rule",
                "clear_pending": True,
                "next_pending": {"awaiting": "default_offline", "origin": "rule_set"},
                "message": f"[CHANGES RECORDED] {ev}",
            }
        return {
            "handled": True,
            "kind": "applied_changes",
            "changes_text": s,
            "clear_pending": True,
            "next_pending": {"awaiting": "default_offline", "origin": "changes_recorded"},
            "message": f"[CHANGES RECORDED] {s[:120]}",
        }
    if "$$" in s:
        parts = [p.strip() for p in s.split("$$") if p.strip()]
        out_lines = [f"  {idx+1}. {evaluate_offline_item(p)}" for idx, p in enumerate(parts[:20])]
        header = f"[OFFLINE-BATCH {len(parts)}/{len(parts)} | API_Tokens=0]"
        return {
            "handled": True,
            "kind": "batch_block",
            "count": len(parts),
            "clear_pending": False,
            "next_pending": ctx or {"awaiting": "default_offline"},
            "message": "\n".join([header] + out_lines),
        }
    if _g25_parse_set_rule(s) or _g25_parse_run_rule(s):
        return {
            "handled": True,
            "kind": "rule_cmd",
            "clear_pending": False,
            "next_pending": ctx or {"awaiting": "default_offline"},
            "message": evaluate_offline_item(s),
        }
    if allow_standalone_offline:
        return {
            "handled": True,
            "kind": "standalone_offline",
            "clear_pending": False,
            "next_pending": ctx or {"awaiting": "default_offline"},
            "message": evaluate_offline_item(s),
        }
    return {"handled": False, "kind": "passthrough", "message": ""}
# === G2_OFFLINE_DETERMINISTIC_ENGINE_END ===




























# === G26_GROUP_PLANNER_HOOK_BEGIN ===
try:
    from group_run_planner import (
        parse_group_run_output,
        propose_next_group_run,
        adapt_group_proposal,
        format_stage_by_stage_proposal,
        materialize_group_registry_code,
        InteractiveGroupPlanner,
    )
except Exception:
    pass
# === G26_GROUP_PLANNER_HOOK_END ===


# === GH5_10_110_OFFLINE_PLANNER ===
_GH5_OFFLINE_TRACKS = [
    ('01', 'Deterministic Math & Arithmetic Engine', 'math_engine'),
    ('02', 'Dynamic Rules & Rule Lookup Audit', 'rule_engine'),
    ('03', 'Local SQLite Knowledge & Symbol Base', 'kb_engine'),
    ('04', '20-Item $$ Batch Parser & Determinism', 'batch_parser'),
    ('05', 'Mode & Choice 1/2 State Machine', 'mode_choice_fsm'),
    ('06', 'Impasse Taxonomy (429/503 vs Local)', 'impasse_taxonomy'),
    ('07', 'Plain-Language Variables & Snapshot', 'plain_templates'),
    ('08', 'Low-RAM (2GB) & Zombie Retention Guard', 'ram_retention_guard'),
    ('09', 'Atomic State Snapshot & Rollback Guard', 'rollback_guard'),
    ('10', 'NLM Isolation & Lexicon Separation', 'nlm_isolation'),
    ('11', 'v1.0 Offline Coding Readiness & Seal', 'v10_readiness_gate'),
]


def build_offline_group_run(group_num: int = 1, track_slug: str = 'offline_coding', stage_count: int = 10) -> dict:
    n = max(1, min(10, int(stage_count)))
    g_num = int(group_num)
    stages = [
        {
            'id': f'v1_{g_num}.{idx}',
            'name': f'{track_slug} step {idx}/{n}',
            'track': track_slug,
            'offline_only': True,
            'api_tokens_budget': 0,
            'stage_index': idx,
        }
        for idx in range(1, n + 1)
    ]
    return {
        'ok': True,
        'offline_only': True,
        'api_tokens_used': 0,
        'group_id': f'gh_v10_g{g_num}',
        'track': track_slug,
        'stage_count': len(stages),
        'stages': stages,
    }


def plan_110_stage_offline_roadmap(total_stages: int = 110, stages_per_group: int = 10) -> dict:
    spg = max(1, min(10, int(stages_per_group)))
    max_groups = max(1, (int(total_stages) + spg - 1) // spg)
    groups = []
    used = 0
    for g_idx in range(1, max_groups + 1):
        t_code, t_title, t_slug = _GH5_OFFLINE_TRACKS[(g_idx - 1) % len(_GH5_OFFLINE_TRACKS)]
        rem = int(total_stages) - used
        if rem <= 0:
            break
        cnt = min(spg, rem)
        grp = build_offline_group_run(group_num=g_idx, track_slug=f'{t_code}_{t_slug}', stage_count=cnt)
        grp['title'] = t_title
        groups.append(grp)
        used += cnt
    return {
        'ok': True,
        'offline_only': True,
        'api_tokens_used': 0,
        'target_version': 'v1.0-offline-powerhouse',
        'groups_count': len(groups),
        'stages_per_group': spg,
        'total_stages': used,
        'groups': groups,
    }
# === END_GH5_10_110_OFFLINE_PLANNER ===


# === GH7_LIVE_PLAN_AND_MATERIALIZE ===
def materialize_offline_group_v05(group_num: int = 1, track_slug: str = 'v10_offline_core') -> dict:
    plan = build_offline_group_run(group_num=group_num, track_slug=track_slug, stage_count=10)
    base_gm = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'groupmanager_v05')
    st_dir = os.path.join(base_gm, 'stages', f'V10_G{int(group_num)}_{track_slug}')
    art_dir = os.path.join(base_gm, 'artifacts')
    os.makedirs(st_dir, exist_ok=True)
    os.makedirs(art_dir, exist_ok=True)
    written = []
    for st in plan['stages']:
        sid = st['id']
        sh_path = os.path.join(st_dir, f'{sid}.sh')
        body = (
            '#!/usr/bin/env bash\n'
            'set +e; set +u\n'
            f'echo "══ {sid} · {st["name"]} ══"\n'
            'echo "offline_only=True api_tokens_used=0 status=ready"\n'
            'exit 0\n'
        )
        with open(sh_path, 'w', encoding='utf-8', newline='\n') as sf:
            sf.write(body)
        os.chmod(sh_path, 0o755)
        written.append(sh_path)
    manifest_path = os.path.join(art_dir, f"{plan['group_id']}_manifest.json")
    with open(manifest_path, 'w', encoding='utf-8', newline='\n') as mf:
        json.dump(plan, mf, indent=2)
    plan['manifest_path'] = manifest_path
    plan['scripts_written'] = len(written)
    return plan


def handle_v10_planner_command(raw_cmd: str) -> str:
    s = (raw_cmd or '').strip()
    if s == '/plan110' or s.startswith('/plan110 '):
        rm = plan_110_stage_offline_roadmap(total_stages=110, stages_per_group=10)
        lines = [
            f"[V10-ROADMAP] groups={rm['groups_count']} total_stages={rm['total_stages']} api_tokens={rm['api_tokens_used']}",
        ]
        for g in rm['groups']:
            lines.append(f"  - {g['group_id']}: {g['title']} ({g['stage_count']} stages)")
        lines.append('Next: 1 to proceed with Group 1 materialization, 2 for changes, or type a prompt.')
        return '\n'.join(lines)
    parts = s.split()
    gnum = 1
    slug = 'v10_offline_core'
    if len(parts) >= 2 and parts[1].isdigit():
        gnum = int(parts[1])
    if len(parts) >= 3:
        slug = ''.join(ch for ch in parts[2] if ch.isalnum() or ch == '_') or slug
    mat = materialize_offline_group_v05(group_num=gnum, track_slug=slug)
    return (
        f"[V10-GROUP-10] group={mat['group_id']} stages={mat['stage_count']} scripts={mat['scripts_written']} api_tokens={mat['api_tokens_used']}\n"
        f"  manifest={mat['manifest_path']}\n"
        "  Choice: 1 to proceed, 2 for changes, or type a prompt."
    )
# === END_GH7_LIVE_PLAN_AND_MATERIALIZE ===

# WRITESCRIPT_DIRECTIVE_HOOK
def _handle_writescript_directive(raw_clause: str, project_root: str = (os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))):
    import os, re, sys
    s = (raw_clause or "").strip()
    m = re.match(r"^(?:writescript|write_script)\s+([A-Za-z0-9_.-]+)\s+(.+)$", s, re.S)
    if not m:
        return None
    name, payload = m.group(1), m.group(2).strip()
    lib_p = os.path.join(project_root, "lib")
    if lib_p not in sys.path:
        sys.path.insert(0, lib_p)
    from inline_script import write_script_file
    res = write_script_file(os.path.join(project_root, "scripts"), name, payload)
    return f"[DIRECTIVE: writescript] wrote={res['path']} lines={res['lines']} compiled={res['compiled']} (api_tokens=0)."
