from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DEFAULT_DB = Path(__file__).resolve().parent.parent / "db" / "harness_v1.sqlite"
_TRACE_DDL = (
    "CREATE TABLE IF NOT EXISTS parser_token_traces (\n"
    "    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, direction TEXT NOT NULL,\n"
    "    raw_input TEXT NOT NULL, detected_intent TEXT NOT NULL, route TEXT NOT NULL,\n"
    "    thinking_steps TEXT NOT NULL, parsed_directive TEXT NOT NULL, natural_report TEXT NOT NULL,\n"
    "    sqlite_hits INTEGER NOT NULL DEFAULT 0, confidence REAL NOT NULL DEFAULT 0.0,\n"
    "    raw_chars INTEGER NOT NULL DEFAULT 0, compact_chars INTEGER NOT NULL DEFAULT 0,\n"
    "    saved_tokens_est INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'ok'\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_ptt_ts ON parser_token_traces(ts DESC);\n"
    "CREATE INDEX IF NOT EXISTS idx_ptt_dir ON parser_token_traces(direction);\n"
)


def resolve_harness_db(db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else _DEFAULT_DB


def ensure_trace_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_TRACE_DDL)
    conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tok(s: str) -> int:
    return max(1, (len(s) + 3) // 4) if s else 0


def _has_tbl(c: sqlite3.Connection, n: str) -> bool:
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (n,)).fetchone() is not None


def _cols(c: sqlite3.Connection, n: str) -> list[str]:
    return [r[1] for r in c.execute(f"PRAGMA table_info({n})").fetchall()]


def _tokens(text: str) -> list[str]:
    stop = {"the", "and", "for", "with", "from", "into", "this", "that", "what", "how", "show", "check", "run", "find"}
    out: list[str] = []
    for t in re.findall(r"[A-Za-z_][A-Za-z0-9_./:-]{2,}", text):
        if t.lower() not in stop and t.lower() not in [x.lower() for x in out]:
            out.append(t)
    return out[:6]


def _query_kb(c: sqlite3.Connection, q: str) -> dict[str, Any]:
    toks = _tokens(q)
    h: dict[str, Any] = {"symbols": [], "rules": [], "patterns": [], "notes": [], "total": 0}
    if not toks:
        return h
    if _has_tbl(c, "code_symbols") and {"file_path", "symbol_type", "symbol_name"}.issubset(set(_cols(c, "code_symbols"))):
        for t in toks[:4]:
            lk = f"%{t}%"
            for r in c.execute("SELECT file_path,symbol_type,symbol_name,COALESCE(line_start,0) FROM code_symbols WHERE symbol_name LIKE ? OR file_path LIKE ? LIMIT 4", (lk, lk)).fetchall():
                it = f"{r[0]}:{r[2]} ({r[1]}@L{r[3]})"
                if it not in h["symbols"]:
                    h["symbols"].append(it)
    for tbl, key in (("g3_dynamic_rules", "rules"), ("local_patterns", "patterns")):
        if _has_tbl(c, tbl):
            cs = [col for col in _cols(c, tbl) if col != "id"][:3]
            if cs:
                wh = " OR ".join(f"CAST({col} AS TEXT) LIKE ?" for col in cs)
                for t in toks[:3]:
                    lk = f"%{t}%"
                    for r in c.execute(f"SELECT {', '.join(cs)} FROM {tbl} WHERE {wh} LIMIT 3", tuple([lk] * len(cs))).fetchall():
                        it = " | ".join(str(v)[:60] for v in r if v is not None)
                        if it and it not in h[key]:
                            h[key].append(it)
    if _has_tbl(c, "notes_fts"):
        for t in toks[:3]:
            try:
                for r in c.execute("SELECT snippet(notes_fts, -1, '', '', '...', 12) FROM notes_fts WHERE notes_fts MATCH ? LIMIT 3", (t,)).fetchall():
                    it = str(r[0]).strip()
                    if it and it not in h["notes"]:
                        h["notes"].append(it)
            except sqlite3.Error:
                pass
    h["total"] = sum(len(h[k]) for k in ("symbols", "rules", "patterns", "notes"))
    return h


def _log(dbf: Path, d: str, raw: str, intent: str, route: str, think: list[str], drv: str, rep: str, hits: int, conf: float, st: str = "ok") -> int:
    dbf.parent.mkdir(parents=True, exist_ok=True)
    rc, cc = len(raw), len(drv)
    saved = max(0, _tok(raw) - _tok(drv))
    with sqlite3.connect(str(dbf), timeout=5) as c:
        ensure_trace_schema(c)
        cur = c.execute(
            "INSERT INTO parser_token_traces (ts,direction,raw_input,detected_intent,route,thinking_steps,"
            "parsed_directive,natural_report,sqlite_hits,confidence,raw_chars,compact_chars,saved_tokens_est,status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_now(), d, raw[:1000], intent, route, json.dumps(think, ensure_ascii=False), drv[:400], rep[:1000], hits, round(conf, 3), rc, cc, saved, st),
        )
        tid = int(cur.lastrowid)
        if _has_tbl(c, "token_events") and {"ts", "route", "raw_chars", "compact_chars", "saved_tokens_est", "detail"}.issubset(set(_cols(c, "token_events"))):
            c.execute(
                "INSERT INTO token_events (ts,route,raw_chars,compact_chars,ctx_tokens_est,api_prompt_tokens,api_out_tokens,saved_tokens_est,bloat_flag,detail) "
                "VALUES (?,?,?,?,?,0,0,?,0,?)",
                (_now(), f"parser:{route}", rc, cc, _tok(drv), saved, f"trace#{tid}:{intent}"),
            )
        c.commit()
    return tid


def nl_to_directive(text: str, db_path: str | Path | None = None, log_trace: bool = True) -> dict[str, Any]:
    q, low = text.strip(), text.strip().lower()
    dbf = resolve_harness_db(db_path)
    kb = {"symbols": [], "rules": [], "patterns": [], "notes": [], "total": 0}
    if dbf.exists():
        with sqlite3.connect(str(dbf), timeout=5) as c:
            kb = _query_kb(c, q)
    think = [f"tokens={_tokens(q)}", f"sqlite_hits={kb['total']}"]
    fm = re.search(r"([A-Za-z0-9_/-]+\.py)", q)
    sym_t = kb["symbols"][0].split(" ")[0] if kb["symbols"] else (fm.group(1) if fm else "")
    tgt = sym_t.split(":")[0] if sym_t else ""
    st = "ok"
    if re.search(r"\b(calc|compute|math|evaluate)\b", low) or re.fullmatch(r"[\d\s+\-*/().]+", q):
        expr = re.sub(r"^(calc|compute|math|evaluate)\s+", "", q, flags=re.I).strip()
        intent, route, drv, conf = "math_eval", "local_math", f"$$ math ({expr})", 0.94
        rep = f"Translated math request into local `{drv}`."
    elif re.search(r"\b(cycle|specialist|adaptive)\b", low):
        intent, route, drv, conf, rep = "run_cycle", "cycle_agent", "$$cycle", 0.88, "Mapped cycle request to offline `$$cycle` runner."
    elif tgt and re.search(r"\b(check|syntax|ast|lint|verify)\b", low):
        intent, route, drv, conf, rep = "verify_syntax", "ide_check", f"$check :{tgt}", 0.91, f"Mapped syntax verification for `{tgt}` to `$check :{tgt}`."
    elif tgt and re.search(r"\b(diff|changes|compare)\b", low):
        intent, route, drv, conf, rep = "inspect_diff", "ide_diff", f"$diff :{tgt}", 0.90, f"Mapped diff inspection for `{tgt}` to `$diff :{tgt}`."
    elif tgt and re.search(r"\b(deps|dependencies|imports)\b", low):
        intent, route, drv, conf, rep = "inspect_deps", "ide_deps", f"$deps :{tgt}", 0.90, f"Mapped import check for `{tgt}` to `$deps :{tgt}`."
    elif tgt and re.search(r"\b(run|execute|test)\b", low):
        intent, route, drv, conf, rep = "run_script", "ide_run", f"$run -c :{tgt}", 0.89, f"Mapped execution request for `{tgt}` to `$run -c :{tgt}`."
    elif kb["symbols"]:
        sym = kb["symbols"][0].split(":")[1].split(" ")[0]
        intent, route, drv, conf, rep = "symbol_lookup", "sqlite_kb", f"$grep {sym} :{tgt}", 0.86, f"Located `{sym}` in `{tgt}` via SQLite KB -> `$grep {sym} :{tgt}`."
    elif kb["rules"] or kb["notes"] or kb["patterns"]:
        intent, route, drv, conf = "kb_lookup", "sqlite_kb", "$status", 0.78
        rep = "Matched offline SQLite KB: " + "; ".join((kb["rules"] + kb["notes"] + kb["patterns"])[:2])
    else:
        st = "impasse"
        intent, route, drv, conf, rep = "offline_impasse", "honest_limit", "$status", 0.35, "Offline honest limit: no matching local rule, symbol, or note in SQLite."
    if kb["symbols"]:
        think.append(f"symbol={kb['symbols'][0]}")
    think.append(f"selected={drv}")
    tid = _log(dbf, "nl_to_code", q, intent, route, think, drv, rep, kb["total"], conf, st) if log_trace else 0
    return {"direction": "nl_to_code", "intent": intent, "route": route, "directive": drv, "natural_report": rep, "thinking_steps": think, "sqlite_hits": kb["total"], "confidence": conf, "status": st, "trace_id": tid}


def directive_or_run_to_report(text: str, kind: str = "auto", db_path: str | Path | None = None, log_trace: bool = True) -> dict[str, Any]:
    raw, dbf = text.strip(), resolve_harness_db(db_path)
    think = [f"kind={kind}", f"chars={len(raw)}"]
    if any(k in raw for k in ("Traceback", "EXIT rc=", "SyntaxWarning", "SyntaxError")):
        rc_m = re.search(r"EXIT rc=(\d+)", raw)
        rc = int(rc_m.group(1)) if rc_m else (1 if ("Error" in raw or "Traceback" in raw) else 0)
        em = re.search(r"([A-Za-z]+(?:Error|Warning):\s*[^\n]+)", raw)
        fm = re.search(r'File\s+"([^"]+)",\s+line\s+(\d+)', raw)
        if rc != 0 or em:
            where = f"{Path(fm.group(1)).name}:{fm.group(2)}" if fm else "script"
            cause = em.group(1).strip() if em else f"exit rc={rc}"
            intent, route, st, conf = "diagnose_failure", "run_report", "fail", 0.93
            drv = f"$check :{Path(fm.group(1)).name}" if fm else "$status"
            rep = f"Run failed at {where} ({cause}). Inspect and fix before re-running."
        else:
            dm = re.search(r"dur=([0-9]+ms|[0-9.]+s)", raw)
            intent, route, st, conf, drv = "summarize_pass", "run_report", "ok", 0.95, "$status"
            rep = f"Run succeeded cleanly (EXIT rc=0, duration {dm.group(1) if dm else 'n/a'})."
        think.append(f"rc={rc}")
    elif raw.startswith("$$"):
        intent, route, st, conf = "explain_batch_cmd", "code_to_nl", "ok", 0.92
        drv = raw.split("\n", 1)[0][:120]
        rep = f"Batch directive `{drv}` executes in the offline `$$` controller."
        think.append("prefix=$$")
    elif raw.startswith("$"):
        ps = raw.split()
        verb = ps[0]
        tgt = ps[1] if len(ps) > 1 and not ps[1].startswith("-") else (ps[2] if len(ps) > 2 else "")
        intent, route, st, conf, drv = "explain_verb", "code_to_nl", "ok", 0.91, f"{verb} {tgt}".strip()
        desc = {"$snapshot": "captures rollback snapshot", "$create": "writes a file" + (" and verifies AST" if "-c" in ps else ""), "$run": "executes script", "$check": "verifies AST, py_compile, and strict syntax guards on", "$diff": "displays diff for", "$deps": "lists imports for", "$grep": "searches code for"}.get(verb, f"executes `{verb}` on")
        rep = f"Directive `{drv}` {desc} {tgt or 'the workspace'}.".strip()
        think.append(f"verb={verb}")
    else:
        cln = re.sub(r"\s+", " ", re.sub(r"tbl:[^;\n]+", "", raw)).strip(" ;|")
        intent, route, st, conf, drv = "summarize_note", "note_report", "ok", 0.80, "$notes"
        rep = f"Note summary: {cln[:260]}" if cln else "Note contained no readable summary text."
        think.append("cleaned_note=1")
    tid = _log(dbf, route, raw, intent, route, think, drv, rep, 0, conf, st) if log_trace else 0
    return {"direction": route, "intent": intent, "route": route, "directive": drv, "natural_report": rep, "thinking_steps": think, "sqlite_hits": 0, "confidence": conf, "status": st, "trace_id": tid}


def parse_bidirectional(text: str, db_path: str | Path | None = None, log_trace: bool = True) -> dict[str, Any]:
    s = text.strip()
    if s.startswith("$") or any(k in s for k in ("Traceback", "EXIT rc=", "SyntaxWarning")):
        return directive_or_run_to_report(s, db_path=db_path, log_trace=log_trace)
    return nl_to_directive(s, db_path=db_path, log_trace=log_trace)


def format_offline_honest(query: str, raw_hits: list[str] | None = None, db_path: str | Path | None = None) -> str:
    hits = [re.sub(r"\s+", " ", re.sub(r"tbl:[^;\n]+", "", h)).strip(" ;|") for h in (raw_hits or []) if h and not h.startswith("tbl:")]
    if hits:
        return f"[OFFLINE] Local SQLite knowledge for '{query[:60]}': {'; '.join(hits[:2])}"
    parsed = nl_to_directive(query, db_path=db_path, log_trace=True)
    if parsed["status"] != "impasse":
        return f"[OFFLINE] {parsed['natural_report']}"
    return f"[OFFLINE-HONEST] No live API or matching offline rule/KB hit for '{query[:72]}'."


def recent_traces(limit: int = 8, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    dbf = resolve_harness_db(db_path)
    if not dbf.exists():
        return []
    with sqlite3.connect(str(dbf), timeout=5) as c:
        if not _has_tbl(c, "parser_token_traces"):
            return []
        rows = c.execute("SELECT id,ts,direction,detected_intent,route,parsed_directive,natural_report,thinking_steps,sqlite_hits,confidence,saved_tokens_est,status FROM parser_token_traces ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r[0], "ts": r[1], "direction": r[2], "intent": r[3], "route": r[4], "directive": r[5], "report": r[6], "thinking": json.loads(r[7]), "sqlite_hits": r[8], "confidence": r[9], "saved_tokens_est": r[10], "status": r[11]} for r in rows]


def format_debug_traces(limit: int = 5, db_path: str | Path | None = None) -> str:
    rows = recent_traces(limit=limit, db_path=db_path)
    if not rows:
        return "No parser traces recorded yet."
    return "\n".join(["Parser Thinking & Token Debug (latest):"] + [f"  #{r['id']} [{r['direction']}|{r['status']}|conf={r['confidence']:.2f}|saved={r['saved_tokens_est']}t] {r['directive']} :: {' -> '.join(r['thinking'][:3])} => {r['report'][:90]}" for r in rows])
