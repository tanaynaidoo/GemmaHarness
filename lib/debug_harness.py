import os
import sqlite3
import time
import traceback


def db_path() -> str:
    return os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')


def emit_failure_breakdown(stage: str, reason: str, task: str = "", mode: str = "", exc: Exception = None) -> dict:
    exc_str = None
    frame_str = None
    if exc is not None:
        exc_str = f"{type(exc).__name__}: {exc}"
        frames = traceback.format_tb(exc.__traceback__)
        if frames:
            frame_str = frames[-1].strip().replace("\n", " | ")

    p = db_path()
    db_ok = os.path.isfile(p)
    db_err = None
    tables = 0
    if db_ok:
        try:
            conn = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=3.0)
            tables = len(conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
            conn.close()
        except Exception as _e:
            db_ok = False
            db_err = str(_e)

    info = {
        "stage": str(stage),
        "mode": str(mode or "n/a"),
        "task": str(task or "")[:180],
        "reason": str(reason or "failure"),
        "exc": exc_str,
        "frame": frame_str,
        "db_ok": db_ok,
        "tables": tables,
        "db_err": db_err,
    }
    print(
        f"[DEBUG-BREAKDOWN] stage={info['stage']} mode={info['mode']} "
        f"task={info['task']!r} reason={info['reason']} exc={info['exc']} "
        f"frame={info['frame']} db_ok={info['db_ok']} tables={info['tables']} db_err={info['db_err']}",
        flush=True,
    )
    return info


def parse_tasks(tasks) -> list:
    if isinstance(tasks, (list, tuple)):
        return [str(x).strip() for x in tasks if str(x).strip()]
    return [part.strip() for part in str(tasks or "").split("$$") if part.strip()]


def _read_mem_available_kb() -> int:
    if os.path.isfile("/proc/meminfo"):
        with open("/proc/meminfo", "r", encoding="utf-8", errors="replace") as mf:
            for ln in mf:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1])
    return 0


def _run_stress_probe(iterations: int = 3) -> tuple:
    iters = max(1, min(int(iterations), 10))
    p = db_path()
    bk_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'backups')
    for _ in range(iters):
        avail_kb = _read_mem_available_kb()
        if avail_kb <= 60000:
            return False, f"stress_low_mem avail_kb={avail_kb}"
        if not os.path.isfile(p):
            return False, "stress_db_missing"
        conn = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=3.0)
        conn.execute("SELECT 1").fetchone()
        conn.close()
    bk_cnt = len(os.listdir(bk_dir)) if os.path.isdir(bk_dir) else 0
    return True, f"stress_ok iters={iters} avail_kb={_read_mem_available_kb()} backups={bk_cnt}"


def _persist_batch_summary(session_id: str, summary_line: str) -> bool:
    p = db_path()
    if not os.path.isfile(p):
        return False
    compact = str(summary_line or "")[:1100]
    for attempt in range(3):
        try:
            conn = sqlite3.connect(p, timeout=6.0)
            conn.execute("PRAGMA busy_timeout = 6000")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            wrote = False
            if "working_memory" in tables:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(working_memory)").fetchall()}
                if {"session_id", "role", "content", "token_est", "created_at"}.issubset(cols):
                    conn.execute(
                        "INSERT INTO working_memory(session_id, role, content, token_est, created_at) VALUES(?, ?, ?, ?, ?)",
                        (str(session_id or "v05_mod"), "debug_harness", compact, len(compact.encode("utf-8")), time.time()),
                    )
                    wrote = True
            conn.commit()
            conn.close()
            if wrote:
                return True
        except Exception:
            time.sleep(0.05 * (attempt + 1))
    return False


def recall_last_batch() -> dict:
    p = db_path()
    if not os.path.isfile(p):
        return {"ok": False, "report": "SQLite DB missing."}
    try:
        conn = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=4.0)
        row = conn.execute(
            "SELECT session_id, content, created_at FROM working_memory "
            "WHERE content LIKE '[BATCH_MEM]%' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.close()
        if not row:
            return {"ok": False, "report": "No prior [BATCH_MEM] row in working_memory."}
        return {"ok": True, "session_id": row[0], "report": f"COHERENT BATCH REPORT | {str(row[1])[:1200]}"}
    except Exception as _e:
        return {"ok": False, "report": f"recall_error: {_e}"}


def run_modular_batch(tasks, session_id: str = "v05_mod", allow_live_api: bool = False, verbose: bool = True) -> dict:
    t0 = time.perf_counter()
    task_list = parse_tasks(tasks)
    items = []
    passed = 0
    failed = 0

    for idx, tsk in enumerate(task_list, 1):
        low = tsk.lower()
        it_t0 = time.perf_counter()
        ok_item = True
        mode = "modular_task"
        summary = f"recorded: {tsk[:120]}"
        try:
            if low in ("recall_batch", "batch_report", "last_batch"):
                mode = "recall_batch"
                rec = recall_last_batch()
                ok_item = bool(rec.get("ok"))
                summary = str(rec.get("report"))[:1200]
            elif low in ("token_audit", "exact_tokens"):
                mode = "token_audit"
                try:
                    import token_harness as _th
                    snap = _th.exact_token_snapshot()
                    ok_item = bool(snap.get("ok"))
                    summary = (
                        f"events={snap.get('events', 0)} last_in={snap.get('last_in', 0)} "
                        f"last_out={snap.get('last_out', 0)} sum_in={snap.get('total_api_prompt_tokens', 0)} "
                        f"sum_out={snap.get('total_api_out_tokens', 0)} local_batch_api_tokens=0"
                    )
                except Exception as _te:
                    ok_item = False
                    summary = f"token_audit_err: {_te}"
            elif low == "memcheck":
                mode = "memcheck"
                avail_kb = _read_mem_available_kb()
                ok_item = avail_kb > 60000
                summary = f"mem_ok={ok_item} avail_kb={avail_kb}"
            elif low == "stress3" or low.startswith("stress"):
                mode = "stress_probe"
                iters = 5 if "5" in low else 3
                ok_item, summary = _run_stress_probe(iterations=iters)
            elif low == "audit":
                mode = "backup_audit"
                bk_dir = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'backups')
                cnt = len(os.listdir(bk_dir)) if os.path.isdir(bk_dir) else 0
                ok_item = True
                summary = f"backups_present={cnt}"
        except Exception as _exc:
            ok_item = False
            summary = f"error: {_exc}"
            emit_failure_breakdown("batch_item_exc", str(_exc), task=tsk, mode=mode, exc=_exc)

        if not ok_item:
            failed += 1
            emit_failure_breakdown("batch_item", summary, task=tsk, mode=mode)
        else:
            passed += 1

        items.append({
            "num": idx,
            "task": tsk,
            "mode": mode,
            "ok": ok_item,
            "elapsed_s": round(time.perf_counter() - it_t0, 4),
            "summary": summary,
        })

    total = len(items)
    elapsed = round(time.perf_counter() - t0, 4)
    ok_all = (total > 0 and failed == 0)
    mem_line = (
        f"[BATCH_MEM] batch={total} passed={passed} failed={failed} elapsed={elapsed}s | "
        + "; ".join(f"#{x['num']} [{'OK' if x['ok'] else 'FAIL'}] {x['task'][:30]} -> {x['summary'][:55]}" for x in items[:12])
    )
    persisted = _persist_batch_summary(session_id, mem_line)

    out = {
        "ok": ok_all,
        "total_items": total,
        "passed": passed,
        "failed": failed,
        "elapsed_s": elapsed,
        "items": items,
        "memory_persisted": persisted,
        "api_tokens_used": 0,
    }

    if verbose:
        print(f"[V05-MOD-BATCH] Queued={total} Passed={passed} Failed={failed} Time={elapsed}s DBMem={persisted} API_Tokens=0", flush=True)
        for x in items:
            print(f"  [{x['num']}/{total}] {'PASS' if x['ok'] else 'FAIL'} ({x['elapsed_s']}s · {x['mode']}) {x['task']} -> {x['summary']}", flush=True)

    return out
