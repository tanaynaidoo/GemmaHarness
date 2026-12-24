import os
import re
import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

import memory as m1
import config_bridge as cb

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TELEMETRY_JSONL = os.path.join(HARNESS_ROOT, "logs", "v1_telemetry.jsonl")
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-2.5-flash"

FILLER_PHRASES = (
    "please ",
    "can you ",
    "could you ",
    "i was wondering if ",
    "basically ",
    "kind of ",
    "sort of ",
    "just ",
    "actually ",
)

SYMBOL_STOPWORDS = {
    "where", "is", "are", "the", "a", "an", "defined", "definition",
    "in", "of", "for", "to", "how", "what", "why", "when", "who",
    "which", "with", "from", "find", "show", "check", "get", "tell",
    "me", "it", "this", "that", "function", "class", "symbol", "method",
    "file", "line", "signature", "explain", "compare", "saves", "tokens",
    "memory", "settings", "json", "sqlite", "fts5", "offline", "harness",
    "observations", "recent", "history",
}

CODE_LOOKUP_INTENT_WORDS = {
    "where", "defined", "definition", "symbol", "function", "class",
    "method", "file", "line", "signature", "ast", "import", "module",
}


def est_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def has_code_lookup_intent(text: str) -> bool:
    words = set(re.findall(r"[a-z_][a-z0-9_]*", (text or "").lower()))
    return bool(words & CODE_LOOKUP_INTENT_WORDS)


def extract_symbol_candidates(text: str) -> List[str]:
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text or "")
    out: List[str] = []
    for tok in tokens:
        low = tok.lower()
        if low in SYMBOL_STOPWORDS:
            continue
        if ("_" in tok) or any(ch.isupper() for ch in tok[1:]) or (len(tok) >= 5 and low not in SYMBOL_STOPWORDS):
            if tok not in out:
                out.append(tok)
    return out[:5]


def compact_input(raw_text: str) -> str:
    s = (raw_text or "").strip()
    if not s:
        return ""
    if s.startswith("/") or s.startswith("$$LA:"):
        return re.sub(r"\s+", " ", s)
    low = s.lower()
    for phrase in FILLER_PHRASES:
        if low.startswith(phrase):
            s = s[len(phrase):].strip()
            low = s.lower()
    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    dedup_lines: List[str] = []
    for ln in lines:
        if not dedup_lines or dedup_lines[-1] != ln:
            dedup_lines.append(ln)
    joined = " | ".join(dedup_lines) if len(dedup_lines) > 1 else dedup_lines[0]
    return re.sub(r"\s+", " ", joined).strip()


def _extract_json_object(txt: str) -> Optional[Dict[str, Any]]:
    t = txt.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t).strip()
    start = t.find("{")
    end = t.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(t[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _looks_like_complete_prose(txt: str) -> bool:
    t = txt.strip()
    if t.startswith("{") or t.startswith("Indexed symbols ->"):
        return False
    return len(t) >= 55 and (" " in t) and t[-1] in ".!?"


def hydrate_terse_output(terse_text: str, topic: str = "harness", already_complete: bool = False) -> str:
    txt = (terse_text or "").strip()
    if not txt:
        return "No response content was returned."
    if already_complete or _looks_like_complete_prose(txt):
        return re.sub(r"\s+", " ", txt)

    obj = _extract_json_object(txt)
    if obj is not None:
        status = str(obj.get("status", "ok")).strip()
        summary = str(obj.get("summary") or obj.get("msg") or obj.get("action") or "").strip()
        detail = str(obj.get("detail") or "").strip()
        if summary and len(summary) >= 20 and not summary.startswith("handled "):
            s_clean = summary.strip("`").rstrip(".!?")
            if detail and detail not in ("no_api_key",):
                return f"{s_clean} ({detail.rstrip('.!?')})."
            return f"{s_clean}."
        parts = [f"Status is {status}"]
        if summary:
            parts.append(summary.strip("`").rstrip(".!?"))
        if detail and detail not in ("no_api_key",):
            parts.append(detail.rstrip(".!?"))
        return ". ".join(parts) + "."

    cleaned = re.sub(r"\s+", " ", txt).strip("`").rstrip(".!?")
    if len(cleaned) >= 20:
        return f"{cleaned}."
    return f"Response ({topic}): {cleaned}."


def classify_local_route(raw_text: str) -> Optional[Dict[str, Any]]:
    s = (raw_text or "").strip()
    if not s:
        return {"intent": "empty", "reply": "Empty input received; nothing sent to the API."}
    if re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
        return {
            "intent": "lone_number",
            "reply": f"Trivial guard caught lone numeric input '{s}' locally with 0 API tokens.",
        }
    if s in ("/help", "/tokens", "/memory", "/symbols", "/notes", "/stats"):
        return {
            "intent": f"local_cmd:{s}",
            "reply": f"Local harness command '{s}' handled locally with 0 API tokens.",
        }
    return None


def _overlap_score(query_text: str, candidate_text: str) -> int:
    q_words = set(re.findall(r"[a-z_][a-z0-9_]{2,}", (query_text or "").lower()))
    c_words = set(re.findall(r"[a-z_][a-z0-9_]{2,}", (candidate_text or "").lower()))
    return len(q_words & c_words)


def _build_bounded_context(
    raw_text: str,
    notes: List[Dict[str, Any]],
    syms: List[Dict[str, Any]],
    obs_rows: List[Any],
    max_short_ctx: int,
    max_long_ctx: int = 48,
) -> tuple[str, int]:
    is_short = len((raw_text or "").strip()) <= 45
    budget = max_short_ctx if is_short else max_long_ctx
    scored: List[tuple[int, str]] = []

    for s in syms:
        txt = f"sym:{s['file_path']}:{s['line_start']} {s['signature']}"
        ov = _overlap_score(raw_text, txt)
        scored.append((ov + 3, txt))

    for n in notes:
        txt = f"note:{n['title']}={n['body'][:80]}"
        ov = _overlap_score(raw_text, txt)
        if ov > 0:
            scored.append((ov + 1, txt))

    for o in obs_rows:
        txt = f"obs:{o['category']}={o['summary'][:70]}"
        ov = _overlap_score(raw_text, txt)
        if ov > 0:
            scored.append((ov, txt))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    chosen: List[str] = []
    used_tok = 0
    for _, item in scored:
        t = est_tokens(item)
        if used_tok + t <= budget:
            chosen.append(item)
            used_tok += t
    snippet = " | ".join(chosen)
    return snippet, est_tokens(snippet)

def _load_api_key() -> Optional[str]:
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    for p in (
        os.path.expanduser("~/.config/gemini/harness.env"),
        os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '.env'),
    ):
        if os.path.isfile(p):
            try:
                for line in open(p, "r", encoding="utf-8", errors="replace"):
                    ln = line.strip()
                    for prefix in ("GEMINI_API_KEY=", "GOOGLE_API_KEY="):
                        if ln.startswith(prefix):
                            v = ln[len(prefix):].strip().strip('"').strip("'")
                            if v:
                                return v
            except Exception:
                pass
    return None


def _call_compact_gemini(
    compact_req_json: str,
    model: str = DEFAULT_MODEL,
    timeout: int = 20,
    style: str = "concise",
    has_prior_turns: bool = False,
) -> Dict[str, Any]:
    api_key = _load_api_key()
    if not api_key:
        return {
            "ok": False,
            "mode": "stub_no_key",
            "terse": json.dumps({
                "status": "ok",
                "summary": "offline_stub_reply",
                "detail": "no_api_key",
            }, separators=(",", ":")),
            "prompt_tokens": est_tokens(compact_req_json),
            "out_tokens": 18,
        }
    state_note = "Prior session turns exist in harness memory." if has_prior_turns else "First turn of session; do not claim prior chat memory yet."
    sys_txt = (
        f"Facilitated by a local SQLite harness with bounded ctx. {state_note} "
        "Answer clearly and concisely in 1-2 short sentences using any provided ctx bundle when helpful."
        if (style or "concise").lower() != "technical"
        else f"Facilitated by a local SQLite harness with bounded ctx. {state_note} "
        "Answer concisely with exact technical terms and 1-2 short sentences using any provided ctx bundle."
    )
    url = f"{API_BASE}/{model}:generateContent?key={api_key}"
    body = {
        "systemInstruction": {"parts": [{"text": sys_txt}]},
        "contents": [{"role": "user", "parts": [{"text": compact_req_json}]}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        cands = parsed.get("candidates") or []
        txt = ""
        if cands:
            parts = (cands[0].get("content") or {}).get("parts") or []
            txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        usage = parsed.get("usageMetadata") or {}
        pt = int(usage.get("promptTokenCount") or est_tokens(compact_req_json))
        ot = int(usage.get("candidatesTokenCount") or est_tokens(txt))
        return {"ok": True, "mode": "live_gemini_facilitated", "terse": txt or "No text returned.", "prompt_tokens": pt, "out_tokens": ot}
    except Exception as e:
        return {
            "ok": False,
            "mode": "network_or_api_fallback",
            "terse": json.dumps({
                "status": "fallback",
                "summary": "local_fallback_active",
                "detail": str(e)[:60],
            }, separators=(",", ":")),
            "prompt_tokens": est_tokens(compact_req_json),
            "out_tokens": 18,
        }




def _g15_call_with_retry(
    compact_req_json: str,
    style: str = "concise",
    has_prior_turns: bool = False,
    retries: int = 1,
    backoff_s: float = 0.6,
):
    res = _call_compact_gemini(compact_req_json, style=style, has_prior_turns=has_prior_turns)
    attempt = 0
    while not res.get("ok") and attempt < retries:
        txt = str(res.get("terse") or "")
        if any(code in txt for code in ("429", "503", "502", "504", "Service Unavailable", "Too Many Requests", "timed out", "Temporary failure")):
            time.sleep(backoff_s * (attempt + 1))
            res = _call_compact_gemini(compact_req_json, style=style, has_prior_turns=has_prior_turns)
            attempt += 1
            continue
        break
    return res




def _g28_normalize_fallback(reply_text: str, notes=None, syms=None) -> str:
    txt = str(reply_text or "").strip()
    if txt.startswith("Offline fallback active"):
        return txt
    try:
        return _format_fallback_reply(txt or "timeout_or_network_error", notes or [], syms or [])
    except Exception:
        return f"Offline fallback active ({txt or 'timeout_or_network_error'})."


def log_v1_event(
    route: str,
    raw_text: str,
    compact_text: str,
    ctx_tokens: int,
    api_prompt_tokens: int,
    api_out_tokens: int,
    detail: str = "",
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    raw_c = len(raw_text or "")
    comp_c = len(compact_text or "")
    raw_est = est_tokens(raw_text or "")
    baseline_tokens = 550 + raw_est + 180
    actual_tokens = ctx_tokens + api_prompt_tokens + api_out_tokens
    saved_est = max(0, baseline_tokens - actual_tokens)
    bloat_flag = 1 if (len(raw_text or "") < 45 and ctx_tokens > 30) else 0

    now = time.time()
    rec = {
        "ts": now,
        "day": time.strftime("%Y-%m-%d", time.localtime(now)),
        "route": route,
        "raw_chars": raw_c,
        "compact_chars": comp_c,
        "ctx_tokens_est": int(ctx_tokens),
        "api_prompt_tokens": int(api_prompt_tokens),
        "api_out_tokens": int(api_out_tokens),
        "saved_tokens_est": int(saved_est),
        "bloat_flag": bloat_flag,
        "detail": detail,
    }
    os.makedirs(os.path.dirname(TELEMETRY_JSONL), exist_ok=True)
    with open(TELEMETRY_JSONL, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")

    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    conn.execute(
        """
        INSERT INTO token_events(
            ts, route, raw_chars, compact_chars, ctx_tokens_est,
            api_prompt_tokens, api_out_tokens, saved_tokens_est, bloat_flag, detail
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rec["ts"], rec["route"], rec["raw_chars"], rec["compact_chars"],
            rec["ctx_tokens_est"], rec["api_prompt_tokens"], rec["api_out_tokens"],
            rec["saved_tokens_est"], rec["bloat_flag"], rec["detail"],
        ),
    )
    conn.commit()
    conn.close()
    return rec


def run_thinking_turn(
    raw_text: str,
    session_id: str = "v1_default",
    allow_live_api: bool = False,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    cfg = cb.load_settings()
    trace: List[str] = []

    compacted = compact_input(raw_text)
    raw_tok = est_tokens(raw_text)
    comp_tok = est_tokens(compacted)
    trace.append(
        f"[THINK:PERCEIVE] raw_chars={len(raw_text)} (~{raw_tok}t) -> compact_chars={len(compacted)} (~{comp_tok}t)"
    )

    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    prior_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM working_memory WHERE session_id = ?",
        (session_id,),
    ).fetchone()["c"]
    prev_hint = _last_session_hint(conn, session_id, max_tokens=20)
    m1.add_working_turn(conn, session_id, "user", compacted)
    m1.prune_working_memory(conn, session_id, keep_last=6)

    notes = m1.search_notes(conn, compacted, limit=2)
    code_intent = has_code_lookup_intent(compacted)
    sym_candidates = extract_symbol_candidates(compacted) if code_intent else []
    syms: List[Dict[str, Any]] = []
    for cand in sym_candidates:
        found = m1.find_symbols(conn, cand, limit=2)
        for item in found:
            if item not in syms:
                syms.append(item)
        if len(syms) >= 2:
            break

    obs_rows = conn.execute(
        "SELECT category, summary FROM observations ORDER BY id DESC LIMIT 1"
    ).fetchall()

    trace.append(
        f"[THINK:RECALL] notes={len(notes)} obs={len(obs_rows)} code_intent={code_intent} symbols={len(syms)}"
    )

    local_hit = classify_local_route(raw_text)
    max_short_ctx = int(cfg.get("max_context_tokens_on_short_prompt", 24))
    max_long_ctx = int(cfg.get("max_long_ctx_tokens", 48))
    ctx_snippet, ctx_tok = _build_bounded_context(
        raw_text=raw_text,
        notes=notes,
        syms=syms,
        obs_rows=obs_rows,
        max_short_ctx=max_short_ctx,
        max_long_ctx=max_long_ctx,
    )
    short_thresh = int(cfg.get("short_prompt_char_threshold", 45))
    active_ctx_cap = max_short_ctx if len((raw_text or "").strip()) <= short_thresh else max_long_ctx
    if prev_hint and est_tokens(ctx_snippet) + est_tokens(prev_hint) + 2 <= active_ctx_cap:
        ctx_snippet = f"{ctx_snippet} | prev:{prev_hint}" if ctx_snippet else f"prev:{prev_hint}"
        ctx_tok = est_tokens(ctx_snippet)

    note_written = None
    if local_hit is not None:
        route = "local_zero_api"
        ctx_tok = 0
        trace.append(f"[THINK:ROUTE] local_zero_api (intent={local_hit['intent']}, ctx_tokens=0, api_tokens=0)")
        final_reply = hydrate_terse_output(local_hit["reply"], topic="local", already_complete=True)
        api_p_tok = 0
        api_o_tok = 0
    elif notes and _is_explicit_note_query(compacted):
        route = "local_note_recall"
        ctx_tok = 0
        top_n = notes[0]
        ntitle = top_n.get("title") or "note"
        nbody = _clean_recalled_answer(str(top_n.get("body") or ""))
        trace.append(f"[THINK:ROUTE] local_note_recall (note={ntitle}, ctx_tokens=0, api_tokens=0)")
        final_reply = f"Recalled note `{ntitle}`: {nbody}"
        api_p_tok = 0
        api_o_tok = 0
    elif syms and _is_pure_symbol_query(compacted):
        route = "local_ast_index"
        ctx_tok = 0
        top_s = syms[0]
        trace.append(f"[THINK:ROUTE] local_ast_index (symbol={top_s.get('symbol_name') or top_s.get('name') or 'symbol'}, ctx_tokens=0, api_tokens=0)")
        sym_name = top_s.get("symbol_name") or top_s.get("name") or "symbol"
        sym_kind = top_s.get("symbol_type") or top_s.get("kind") or "symbol"
        sym_file = top_s.get("file_path") or "unknown"
        sym_line = top_s.get("line_start") or top_s.get("line") or "?"
        sym_sig = top_s.get("signature") or sym_name
        final_reply = (
            f"`{sym_name}` ({sym_kind}) is defined in `{sym_file}` "
            f"at line {sym_line} (`{sym_sig}`)."
        )
        api_p_tok = 0
        api_o_tok = 0
    else:
        compact_req = json.dumps({"q": compacted, "ctx": ctx_snippet}, separators=(",", ":"))
        if allow_live_api:
            api_res = _call_compact_gemini(
                compact_req,
                style=str(cfg.get("facilitation_style", "concise")),
                has_prior_turns=(int(prior_cnt) > 0),
            )
            route = api_res["mode"]
            api_p_tok = int(api_res["prompt_tokens"])
            api_o_tok = int(api_res["out_tokens"])
            terse_payload = api_res["terse"]
            if api_res.get("mode") == "network_or_api_fallback":
                terse_payload = _format_fallback_reply(terse_payload, notes, syms)
        else:
            route = "compact_api_stub"
            api_p_tok = est_tokens(compact_req)
            terse_payload = json.dumps({
                "status": "ok",
                "summary": f"facilitated '{compacted[:44]}'",
                "detail": f"ctx={ctx_tok}t",
            }, separators=(",", ":"))
            api_o_tok = est_tokens(terse_payload)
        trace.append(
            f"[THINK:ROUTE] {route} (ctx_tokens={ctx_tok}, req_tokens={api_p_tok}, out_tokens={api_o_tok})"
        )
        final_reply = hydrate_terse_output(terse_payload, topic="v1_facilitated") if cfg.get("hydrate_terse_outputs", True) else terse_payload
        if len(compacted) >= 12:
            nid = m1.upsert_note(
                conn,
                topic="facilitated_turns",
                title=f"turn_{int(time.time())}_{abs(hash(compacted)) % 10000}",
                body=f"Q: {compacted} | ctx={ctx_tok}t -> A: {final_reply[:180]}",
                tags="v1,facilitated",
                source="think_facilitate",
            )
            note_written = f"note#{nid}"
            trace.append(f"[THINK:MEMORIZE] stored {note_written} in SQLite long_term_notes + FTS5")
        else:
            trace.append("[THINK:MEMORIZE] kept in working_memory only (short input)")

    m1.add_working_turn(conn, session_id, "assistant", final_reply)
    conn.close()

    ev = log_v1_event(
        route=route,
        raw_text=raw_text,
        compact_text=compacted,
        ctx_tokens=ctx_tok,
        api_prompt_tokens=api_p_tok,
        api_out_tokens=api_o_tok,
        detail=f"ctx={ctx_tok}t;note={note_written or 'none'}",
        db_path=db_path,
    )
    return {
        "trace": trace,
        "route": route,
        "reply": final_reply,
        "telemetry": ev,
    }






def _extract_clean_note_text(raw_body: str) -> str:
    s = (raw_body or "").strip()
    for marker in (" -> A:", "A:"):
        if marker in s:
            s = s.split(marker, 1)[1].strip()
            break
    if s.endswith("..."):
        s = s[:-3].rstrip()
    return _trim_words(s, 150)


def _is_explicit_obs_query(compacted: str) -> bool:
    low = (compacted or "").strip().lower()
    if len(low) > 75:
        return False
    triggers = ("recall observations", "find observations", "what observations", "observations on ", "observations about ")
    return any(t in low for t in triggers)


def _clean_recalled_answer(raw_body: str) -> str:
    s = (raw_body or "").strip()
    for marker in (" -> A:", "| A:", "A:"):
        if marker in s:
            s = s.split(marker, 1)[1].strip()
            break
    if s.startswith("Q:") and " -> " in s:
        s = s.split(" -> ", 1)[1].strip()
    if s.endswith("..."):
        s = s[:-3].rstrip()
    return _trim_words(s, 150)

def _is_explicit_note_query(compacted: str) -> bool:
    low = (compacted or "").strip().lower()
    if len(low) > 75:
        return False
    triggers = (
        "recall notes",
        "find notes",
        "search notes",
        "saved notes",
        "what notes",
        "note on ",
        "notes on ",
        "notes about ",
    )
    return any(t in low for t in triggers)

def _is_pure_symbol_query(compacted: str) -> bool:
    low = (compacted or "").strip().lower()
    if not has_code_lookup_intent(low):
        return False
    if any(sep in low for sep in (" and ", " why ", " how ", " explain", " compare", " stage ", " refactor")):
        return False
    return len(low) <= 65


def _trim_words(text: str, max_chars: int) -> str:
    t = re.sub(r"\s+", " ", (text or "")).strip()
    if len(t) <= max_chars:
        return t
    cut = t[:max_chars].rsplit(" ", 1)[0].strip()
    return (cut or t[:max_chars]) + "..."


def _last_session_hint(conn: Any, session_id: str, max_tokens: int = 20) -> str:
    rows = conn.execute(
        "SELECT role, content FROM working_memory WHERE session_id = ? ORDER BY id DESC LIMIT 4",
        (session_id,),
    ).fetchall()
    if not rows:
        return ""
    last_user = next((str(r["content"] or "") for r in rows if r["role"] == "user"), "")
    if last_user:
        hint = f"last_q:{_trim_words(last_user, 95)}"
        while est_tokens(hint) > max_tokens and len(hint) > 20:
            hint = _trim_words(hint[:-4], len(hint) - 10)
        return hint
    r0 = rows[0]
    return _trim_words(f"{r0['role']}:{r0['content']}", 80)

def summarize_session_facilitation(session_id: str, db_path: str = m1.DB_PATH) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    wm_rows = conn.execute(
        "SELECT role, content, created_at FROM working_memory WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    note_rows = conn.execute(
        "SELECT id, topic, title, body FROM long_term_notes WHERE source = 'think_facilitate' ORDER BY id DESC LIMIT 5"
    ).fetchall()
    conn.close()
    return {
        "session_id": session_id,
        "working_turns": [dict(r) for r in wm_rows],
        "recent_facilitated_notes": [dict(r) for r in note_rows],
    }




def _format_fallback_reply(raw_reply: str, notes: List[Dict[str, Any]], syms: List[Dict[str, Any]]) -> str:
    clean = (raw_reply or '').strip()
    if clean.startswith('local_fallback_active ('):
        detail = clean[len('local_fallback_active ('):]
        if detail.endswith(')'):
            detail = detail[:-1]
        clean = f'Offline fallback active ({detail})'
    parts = [clean] if clean else ['Offline fallback active']
    if syms:
        s_names = ', '.join(str(s.get('name', s)) for s in syms[:3])
        parts.append(f'Symbols: {s_names}')
    if notes:
        n_titles = ', '.join(str(n.get('title', n.get('topic', 'note'))) for n in notes[:3])
        parts.append(f'Notes: {n_titles}')
    return ' | '.join(parts)

def format_thinking_trace(turn_result: Dict[str, Any]) -> str:
    steps = turn_result.get("trace") or []
    tel = turn_result.get("telemetry") or {}
    header = (
        f"[TRACE route={turn_result.get('route', 'unknown')} "
        f"ctx={tel.get('ctx_tokens_est', 0)}t p={tel.get('api_prompt_tokens', 0)}t "
        f"o={tel.get('api_out_tokens', 0)}t saved~={tel.get('saved_tokens_est', 0)}t]"
    )
    return header + "\n" + "\n".join(f"  {s}" for s in steps)
