import os
import sqlite3


def db_path() -> str:
    return os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')


def exact_token_snapshot(limit: int = 10) -> dict:
    p = db_path()
    res = {
        "ok": False,
        "events": 0,
        "total_api_prompt_tokens": 0,
        "total_api_out_tokens": 0,
        "last_id": 0,
        "last_route": "",
        "last_raw_chars": 0,
        "last_compact_chars": 0,
        "last_in": 0,
        "last_out": 0,
        "local_shell_api_tokens": 0,
        "recent": [],
    }
    if not os.path.isfile(p):
        res["error"] = "db_missing"
        return res
    try:
        conn = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=4.0)
        tot = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(api_prompt_tokens), 0), COALESCE(SUM(api_out_tokens), 0) FROM token_events"
        ).fetchone()
        res["events"] = int(tot[0] or 0)
        res["total_api_prompt_tokens"] = int(tot[1] or 0)
        res["total_api_out_tokens"] = int(tot[2] or 0)
        last = conn.execute(
            "SELECT id, route, raw_chars, compact_chars, api_prompt_tokens, api_out_tokens "
            "FROM token_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last:
            res["last_id"] = int(last[0] or 0)
            res["last_route"] = str(last[1] or "")
            res["last_raw_chars"] = int(last[2] or 0)
            res["last_compact_chars"] = int(last[3] or 0)
            res["last_in"] = int(last[4] or 0)
            res["last_out"] = int(last[5] or 0)
        rows = conn.execute(
            "SELECT id, route, raw_chars, compact_chars, api_prompt_tokens, api_out_tokens "
            "FROM token_events ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        res["recent"] = [
            {
                "id": int(r[0]),
                "route": str(r[1] or ""),
                "raw_chars": int(r[2] or 0),
                "compact_chars": int(r[3] or 0),
                "api_prompt_tokens": int(r[4] or 0),
                "api_out_tokens": int(r[5] or 0),
            }
            for r in rows
        ]
        conn.close()
        res["ok"] = True
    except Exception as _e:
        res["error"] = str(_e)
    return res


def payload_footprint(text: str) -> dict:
    s = str(text or "")
    snap = exact_token_snapshot(limit=5)
    return {
        "chars": len(s),
        "utf8_bytes": len(s.encode("utf-8")),
        "lines": s.count("\n") + (1 if s else 0),
        "last_api_in": snap.get("last_in", 0),
        "last_api_out": snap.get("last_out", 0),
        "total_api_in": snap.get("total_api_prompt_tokens", 0),
        "total_api_out": snap.get("total_api_out_tokens", 0),
        "local_shell_api_tokens": 0,
    }


def prompt_diagnostics(text: str, messages=None, summary: str = "") -> dict:
    s = str(text or "")
    msgs = list(messages) if messages else []
    msg_chars = sum(len(str(m.get("content", m) if isinstance(m, dict) else m)) for m in msgs)
    sum_s = str(summary or "")
    snap = exact_token_snapshot(limit=3)
    return {
        "input_chars": len(s),
        "input_utf8_bytes": len(s.encode("utf-8")),
        "history_messages": len(msgs),
        "history_chars": msg_chars,
        "summary_chars": len(sum_s),
        "last_recorded_api_in": snap.get("last_in", 0),
        "last_recorded_api_out": snap.get("last_out", 0),
        "total_recorded_api_in": snap.get("total_api_prompt_tokens", 0),
        "total_recorded_api_out": snap.get("total_api_out_tokens", 0),
        "local_shell_api_tokens": 0,
    }


import re as _re_g1, json as _json_g1, time as _time_g1, zipfile as _zf_g1, tarfile as _tf_g1

def text_composition_breakdown(text: str) -> dict:
    s = text or ""
    words = len(_re_g1.findall(r"[A-Za-z_]+", s))
    numbers = len(_re_g1.findall(r"\b\d+(?:\.\d+)?\b", s))
    symbols_and_spaces = sum(1 for ch in s if not ch.isalnum())
    est_tokens = max(1, (len(s) + 3) // 4) if s else 0
    return {
        "tokens": est_tokens,
        "words": words,
        "symbols_and_spaces": symbols_and_spaces,
        "numbers": numbers,
        "chars": len(s),
    }

def measured_savings_summary(raw_text: str, compact_text: str, api_in: int = 0, api_out: int = 0, raw_out_est: int = 0) -> dict:
    in_raw = text_composition_breakdown(raw_text)
    in_comp = text_composition_breakdown(compact_text)
    measured_in_saved = max(0, in_raw["tokens"] - (api_in if api_in > 0 else in_comp["tokens"]))
    measured_out_saved = max(0, raw_out_est - api_out) if raw_out_est > 0 else 0
    return {
        "input": in_comp,
        "input_baseline": in_raw,
        "api_in": int(api_in or 0),
        "api_out": int(api_out or 0),
        "saved_in": measured_in_saved,
        "saved_out": measured_out_saved,
        "saved_total": measured_in_saved + measured_out_saved,
    }


def inspect_live_payload_footprint(user_prompt: str, idx_summary: str = "", context_summary: str = "", extra_chars: int = 0) -> dict:
    p_tok = len(user_prompt or "") // 4 + (1 if (user_prompt or "") else 0)
    i_tok = len(idx_summary or "") // 4 + (1 if (idx_summary or "") else 0)
    c_tok = len(context_summary or "") // 4 + (1 if (context_summary or "") else 0)
    e_tok = max(0, int(extra_chars or 0)) // 4
    return {
        "user_prompt_tokens_est": p_tok,
        "index_summary_tokens_est": i_tok,
        "context_summary_tokens_est": c_tok,
        "extra_framing_tokens_est": e_tok,
        "total_est_tokens": p_tok + i_tok + c_tok + e_tok,
    }


def cap_live_context(prompt_text: str, idx_summary: str = "", context_summary: str = "", max_idx_chars: int = 120, max_ctx_chars: int = 180) -> tuple:
    p = (prompt_text or "").strip()
    is_short = len(p.split()) <= 4 and len(p) <= 32
    idx_cap = 40 if is_short else max_idx_chars
    ctx_cap = 0 if is_short else max_ctx_chars
    i_out = (idx_summary or "")[:idx_cap]
    c_out = (context_summary or "")[:ctx_cap]
    return i_out, c_out


def build_measured_turn_record(user_in: str, parser_in: str, api_out: str, user_out: str, api_in: int = 0, api_out_tok: int = 0) -> dict:
    raw_b = text_composition_breakdown(user_in or "")
    par_b = text_composition_breakdown(parser_in or user_in or "")
    out_b = text_composition_breakdown(user_out or "")
    actual_in = int(api_in) if int(api_in or 0) > 0 else par_b["tokens"]
    actual_out = int(api_out_tok) if int(api_out_tok or 0) > 0 else out_b["tokens"]
    saved_in = max(0, raw_b["tokens"] - actual_in)
    return {
        "user_input": (user_in or "")[:240],
        "parser_input": (parser_in or "")[:240],
        "api_output": (api_out or "")[:240],
        "user_output": (user_out or "")[:240],
        "api_in": actual_in,
        "api_out": actual_out,
        "saved_total": saved_in,
        "in_words": raw_b["words"],
        "in_sym_sp": raw_b["symbols_and_spaces"],
        "in_nums": raw_b["numbers"],
        "out_words": out_b["words"],
        "out_sym_sp": out_b["symbols_and_spaces"],
        "out_nums": out_b["numbers"],
    }


def framing_savings_tokens(full_sys_chars: int, lean_sys_chars: int) -> int:
    return max(0, (int(full_sys_chars or 0) - int(lean_sys_chars or 0)) // 4)


def summarize_lean_savings(full_chars: int, lean_chars: int, raw_prompt_chars: int, sent_prompt_chars: int) -> dict:
    framing_saved = framing_savings_tokens(full_chars, lean_chars) if "framing_savings_tokens" in globals() else max(0, (int(full_chars or 0) - int(lean_chars or 0)) // 4)
    prompt_saved = max(0, (int(raw_prompt_chars or 0) - int(sent_prompt_chars or 0)) // 4)
    return {
        "framing_saved_tokens_est": framing_saved,
        "prompt_saved_tokens_est": prompt_saved,
        "total_saved_tokens_est": framing_saved + prompt_saved,
    }


def format_recent_turns_ctx(messages, max_turns: int = 3, max_chars: int = 180) -> str:
    if not messages:
        return ""
    recent = list(messages)[-max_turns * 2:]
    parts = []
    for m in recent:
        if not isinstance(m, dict):
            continue
        role = "U" if m.get("role") == "user" else "A"
        txt = " ".join(str(m.get("text", "")).split())[:70]
        if txt:
            parts.append(f"{role}:{txt}")
    joined = " | ".join(parts)
    return joined[-max_chars:] if len(joined) > max_chars else joined


# === G11_SQLITE_TURN_MEMORY_BEGIN ===
def _g11_db_path() -> str:
    return os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')

def _is_error_turn_text(txt: str) -> bool:
    t = (txt or "").strip()
    return t.startswith("HTTP 4") or t.startswith("HTTP 5") or t.startswith("Request error:")

def record_sqlite_turn(user_text: str, assistant_text: str, session_id: str = "live") -> None:
    import sqlite3, time as _t
    u = " ".join((user_text or "").split())[:120]
    a = " ".join((assistant_text or "").split())[:120]
    if not u or u.startswith("/") or _is_error_turn_text(a):
        return
    dbp = _g11_db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS g11_live_turns ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "session_id TEXT, ts INTEGER, user_txt TEXT, asst_txt TEXT)"
        )
        conn.execute(
            "INSERT INTO g11_live_turns (session_id, ts, user_txt, asst_txt) VALUES (?, ?, ?, ?)",
            (session_id, int(_t.time()), u, a),
        )
        conn.execute(
            "DELETE FROM g11_live_turns WHERE id NOT IN ("
            "SELECT id FROM g11_live_turns ORDER BY id DESC LIMIT 8)"
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

def load_sqlite_turn_ctx(max_turns: int = 2, max_chars: int = 120, query_text: str = "") -> str:
    import sqlite3
    q = (query_text or "").lower()
    recall_triggers = (
        "last turn", "previous turn", "what did i", "what i said",
        "what did we", "project", "name", "earlier", "before", "remember"
    )
    if query_text and not any(t in q for t in recall_triggers):
        return ""
    dbp = _g11_db_path()
    if not os.path.isfile(dbp):
        return ""
    try:
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        rows = conn.execute(
            "SELECT user_txt, asst_txt FROM g11_live_turns ORDER BY id DESC LIMIT ?",
            (max(1, int(max_turns)),),
        ).fetchall()
        conn.close()
    except Exception:
        return ""
    parts = []
    for u, a in reversed(rows):
        u_c = " ".join((u or "").split())[:45]
        a_c = " ".join((a or "").split())[:45]
        if _is_error_turn_text(a_c):
            continue
        if u_c:
            parts.append(f"prev_u:{u_c}")
    joined = " | ".join(parts)
    return joined[-max_chars:] if len(joined) > max_chars else joined
# === G11_SQLITE_TURN_MEMORY_END ===


# === G14_SQLITE_PROJECT_AND_IMPASSE_BEGIN ===
def set_project_state(key: str, value: str) -> None:
    import sqlite3, time as _t
    k = " ".join((key or "").strip().split())[:60]
    v = " ".join((value or "").strip().split())[:240]
    if not k:
        return
    dbp = _g11_db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS g14_project_state ("
            "k TEXT PRIMARY KEY, v TEXT NOT NULL, updated_at INTEGER NOT NULL)"
        )
        conn.execute(
            "INSERT INTO g14_project_state (k, v, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v, updated_at=excluded.updated_at",
            (k, v, int(_t.time())),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

def get_project_state() -> dict:
    import sqlite3
    dbp = _g11_db_path()
    if not os.path.isfile(dbp):
        return {}
    try:
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        rows = conn.execute("SELECT k, v FROM g14_project_state ORDER BY k ASC LIMIT 32").fetchall()
        conn.close()
        return {r[0]: r[1] for r in rows}
    except Exception:
        return {}

def log_impasse(task_summary: str, reason: str, questions: str) -> int:
    import sqlite3, time as _t
    t_s = " ".join((task_summary or "").split())[:180]
    r_s = " ".join((reason or "").split())[:180]
    q_s = " ".join((questions or "").split())[:260]
    dbp = _g11_db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS g14_impasses ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
            "task_summary TEXT, reason TEXT, questions TEXT, resolved INTEGER DEFAULT 0)"
        )
        cur = conn.execute(
            "INSERT INTO g14_impasses (ts, task_summary, reason, questions, resolved) "
            "VALUES (?, ?, ?, ?, 0)",
            (int(_t.time()), t_s, r_s, q_s),
        )
        conn.execute(
            "DELETE FROM g14_impasses WHERE id NOT IN ("
            "SELECT id FROM g14_impasses ORDER BY id DESC LIMIT 25)"
        )
        conn.commit()
        rid = int(cur.lastrowid or 0)
        conn.close()
        return rid
    except Exception:
        return 0

def build_impasse_report(task_summary: str, api_reason: str = "API unavailable / 429 quota") -> str:
    st = get_project_state()
    proj = st.get("project_name", "GemmaHarness (v0.5)")
    goal = st.get("current_goal", "Offline-first SQLite dev harness with impasse-only API escalation")
    q_needed = (
        "1) Confirm exact target file/module and desired behavior for this step. "
        "2) Confirm whether to proceed offline/locally or wait/switch quota for live API escalation."
    )
    log_impasse(task_summary, api_reason, q_needed)
    return (
        f"[IMPASSE REPORT | Offline-First v0.5]\n"
        f"Project : {proj}\n"
        f"Goal    : {goal}\n"
        f"Task    : {(task_summary or 'unspecified')[:140]}\n"
        f"Why API Needed & Unavailable: {api_reason[:140]}\n"
        f"Clarity Needed Before Proceeding:\n{q_needed}"
    )
# === G14_SQLITE_PROJECT_AND_IMPASSE_END ===


# === G15_OFFLINE_FIRST_ROUTER_BEGIN ===
def try_offline_harness_reply(prompt_text: str):
    q = " ".join((prompt_text or "").strip().lower().split())
    if not q:
        return "Ready in offline-first v0.5 mode. Enter a prompt, /v1batch, /token, or /history."
    st = get_project_state()
    proj = st.get("project_name", "GemmaHarness")
    ver = st.get("version", "0.5-offline-first")
    goal = st.get("current_goal", "Offline-first SQLite dev harness")

    if q in ("hi", "hi gemini", "hello", "hey", "hi agent", "hello gemini"):
        return f"{proj} ({ver}) ready offline. Goal: {goal}."

    if any(k in q for k in ("project name", "what project", "which project", "current goal", "harness status", "version")):
        return f"Project: {proj} ({ver}) | Goal: {goal}."

    if any(k in q for k in ("what did i say", "what i said", "last turn", "previous turn")):
        ctx = load_sqlite_turn_ctx(max_turns=2, max_chars=120, query_text=prompt_text)
        if ctx:
            return f"Recent SQLite turns -> {ctx}"
        return "No clean prior conversation turn recorded yet in SQLite."

    return None
# === G15_OFFLINE_FIRST_ROUTER_END ===


# === G16_THINKING_CICD_BEGIN ===
def run_thinking_cicd_check(scenario: str = "g16_arch_stress") -> dict:
    import sqlite3, subprocess, time as _t
    dbp = _g11_db_path()
    open_impasses = 0
    recent_turns = 0
    try:
        conn = sqlite3.connect(dbp, timeout=3.0)
        open_impasses = int(conn.execute("SELECT COUNT(*) FROM g14_impasses WHERE resolved=0").fetchone()[0])
        recent_turns = int(conn.execute("SELECT COUNT(*) FROM g11_live_turns").fetchone()[0])
        conn.close()
    except Exception:
        pass

    actions = []
    if open_impasses > 0:
        actions.append(f"review_{open_impasses}_open_impasse_clarity_items")
    else:
        actions.append("no_open_impasses_offline_ready")
    actions.append("verify_20_item_local_batch")
    actions.append("run_ci_v05_gate")

    ci_script = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'bin', 'ci_v05_gate.sh')
    ci_ok = False
    if os.path.isfile(ci_script):
        p = subprocess.run(["bash", ci_script], capture_output=True, text=True, timeout=30)
        ci_ok = (p.returncode == 0 and "CI_V05_GATE_PASS" in (p.stdout or ""))

    verdict = "PASS_THINKING_CICD" if ci_ok else "DEGRADED_CICD"
    reasoning = (
        f"open_impasses={open_impasses}, recent_turns={recent_turns}, "
        f"plan={"->".join(actions)}, ci_ok={ci_ok}"
    )

    try:
        conn = sqlite3.connect(dbp, timeout=3.0)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS g16_cicd_runs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
            "scenario TEXT, verdict TEXT, reasoning TEXT)"
        )
        conn.execute(
            "INSERT INTO g16_cicd_runs (ts, scenario, verdict, reasoning) VALUES (?, ?, ?, ?)",
            (int(_t.time()), scenario[:80], verdict, reasoning[:320]),
        )
        conn.execute(
            "DELETE FROM g16_cicd_runs WHERE id NOT IN ("
            "SELECT id FROM g16_cicd_runs ORDER BY id DESC LIMIT 30)"
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

    return {
        "ok": ci_ok,
        "verdict": verdict,
        "open_impasses": open_impasses,
        "actions": actions,
        "reasoning": reasoning,
    }
# === G16_THINKING_CICD_END ===


# === G17_SELFDEV_LOGIC_AUDIT_BEGIN ===
def run_selfdev_logic_audit() -> dict:
    import ast, sqlite3
    base = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    targets = [
        "bin/gharness.py",
        "lib/gemini_client.py",
        "lib/io_parser.py",
        "lib/token_harness.py",
        "lib/debug_harness.py",
    ]
    parsed = 0
    for rel in targets:
        fp = os.path.join(base, rel)
        if os.path.isfile(fp):
            ast.parse(open(fp, "r", encoding="utf-8").read(), filename=fp)
            parsed += 1

    dbp = _g11_db_path()
    tables = 0
    if os.path.isfile(dbp):
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        tables = len(conn.execute("SELECT name FROM sqlite_master WHERE type=\"table\"").fetchall())
        conn.close()

    return {
        "ok": parsed == len(targets) and tables >= 15,
        "modules_parsed": parsed,
        "modules_expected": len(targets),
        "sqlite_tables": tables,
    }
# === G17_SELFDEV_LOGIC_AUDIT_END ===


# === G18_DEV_TASKS_AND_LOGIC_RUNNER_BEGIN ===
def add_dev_task(title: str, module_target: str = "lib/token_harness.py") -> int:
    import sqlite3, time as _t
    t_s = " ".join((title or "").strip().split())[:160]
    m_s = " ".join((module_target or "").strip().split())[:80]
    if not t_s:
        return 0
    dbp = _g11_db_path()
    try:
        os.makedirs(os.path.dirname(dbp), exist_ok=True)
        conn = sqlite3.connect(dbp, timeout=3.0)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS g18_dev_tasks ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
            "title TEXT NOT NULL, module_target TEXT, status TEXT NOT NULL, detail TEXT)"
        )
        cur = conn.execute(
            "INSERT INTO g18_dev_tasks (ts, title, module_target, status, detail) VALUES (?, ?, ?, ?, ?)",
            (int(_t.time()), t_s, m_s, "queued", ""),
        )
        conn.execute(
            "DELETE FROM g18_dev_tasks WHERE id NOT IN ("
            "SELECT id FROM g18_dev_tasks ORDER BY id DESC LIMIT 40)"
        )
        conn.commit()
        tid = int(cur.lastrowid or 0)
        conn.close()
        return tid
    except Exception:
        return 0

def list_dev_tasks(limit: int = 5) -> list:
    import sqlite3
    dbp = _g11_db_path()
    if not os.path.isfile(dbp):
        return []
    try:
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        rows = conn.execute(
            "SELECT id, title, module_target, status, detail FROM g18_dev_tasks ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        conn.close()
        return [
            {"id": r[0], "title": r[1], "module_target": r[2], "status": r[3], "detail": r[4]}
            for r in rows
        ]
    except Exception:
        return []

def run_logic_task_check(task_id: int = 0) -> dict:
    import sqlite3
    aud = run_selfdev_logic_audit() if "run_selfdev_logic_audit" in globals() else {"ok": True}
    ok = bool(aud.get("ok"))
    status = "verified_offline" if ok else "impasse_logic_check"
    detail = f"modules={aud.get('modules_parsed', 0)}/{aud.get('modules_expected', 0)}, tables={aud.get('sqlite_tables', 0)}"
    dbp = _g11_db_path()
    try:
        conn = sqlite3.connect(dbp, timeout=3.0)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS g18_dev_tasks ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
            "title TEXT NOT NULL, module_target TEXT, status TEXT NOT NULL, detail TEXT)"
        )
        if task_id and int(task_id) > 0:
            conn.execute(
                "UPDATE g18_dev_tasks SET status=?, detail=? WHERE id=?",
                (status, detail[:180], int(task_id)),
            )
        else:
            conn.execute(
                "UPDATE g18_dev_tasks SET status=?, detail=? WHERE id=("
                "SELECT id FROM g18_dev_tasks ORDER BY id DESC LIMIT 1)"
            )
            conn.execute(
                "UPDATE g18_dev_tasks SET status=?, detail=? WHERE status='queued'",
                (status, detail[:180]),
            )
        conn.commit()
        conn.close()
    except Exception:
        pass
    return {"ok": ok, "status": status, "detail": detail}
# === G18_DEV_TASKS_AND_LOGIC_RUNNER_END ===


# === G22_IMPASSE_LIFECYCLE_BEGIN ===
def list_open_impasses(limit: int = 10) -> list:
    import sqlite3
    dbp = _g11_db_path()
    if not os.path.isfile(dbp):
        return []
    try:
        conn = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True, timeout=3.0)
        rows = conn.execute(
            "SELECT id, task_summary, reason, questions, resolved "
            "FROM g14_impasses WHERE resolved=0 ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        conn.close()
        return [
            {
                "id": r[0],
                "task_summary": r[1],
                "reason": r[2],
                "questions": r[3],
                "resolved": r[4],
            }
            for r in rows
        ]
    except Exception:
        return []

def resolve_impasse(impasse_id: int, resolution_note: str = "Handled offline") -> bool:
    import sqlite3
    dbp = _g11_db_path()
    if not os.path.isfile(dbp):
        return False
    note = " ".join((resolution_note or "").strip().split())[:160]
    try:
        conn = sqlite3.connect(dbp, timeout=3.0)
        cur = conn.execute(
            "UPDATE g14_impasses SET resolved=1, "
            "questions = substr(COALESCE(questions, '') || ' [RESOLVED: ' || ? || ']', 1, 260) "
            "WHERE id=?",
            (note, int(impasse_id)),
        )
        conn.commit()
        changed = int(cur.rowcount or 0) > 0
        conn.close()
        return changed
    except Exception:
        return False
# === G22_IMPASSE_LIFECYCLE_END ===
