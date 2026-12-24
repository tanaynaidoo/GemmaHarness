import os
import sqlite3
from typing import Any, Dict, List

import memory as m1


def compute_stats(db_path: str = m1.DB_PATH) -> Dict[str, Any]:
    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    rows: List[sqlite3.Row] = conn.execute(
        """
        SELECT route, raw_chars, compact_chars, ctx_tokens_est,
               api_prompt_tokens, api_out_tokens, saved_tokens_est, bloat_flag
        FROM token_events
        ORDER BY id ASC
        """
    ).fetchall()

    notes_cnt = conn.execute("SELECT COUNT(*) AS c FROM long_term_notes").fetchone()["c"]
    obs_cnt = conn.execute("SELECT COUNT(*) AS c FROM observations").fetchone()["c"]
    sym_cnt = conn.execute("SELECT COUNT(*) AS c FROM code_symbols").fetchone()["c"]
    pat_cnt = conn.execute("SELECT COUNT(*) AS c FROM local_patterns").fetchone()["c"]
    wm_cnt = conn.execute("SELECT COUNT(*) AS c FROM working_memory").fetchone()["c"]
    conn.close()

    total_turns = len(rows)
    if total_turns == 0:
        return {"total_turns": 0}

    routes: Dict[str, int] = {}
    route_prompt_sums: Dict[str, int] = {}
    route_out_sums: Dict[str, int] = {}
    zero_api = 0
    prompt_toks: List[int] = []
    out_toks: List[int] = []
    ctx_toks: List[int] = []
    live_prompt_toks: List[int] = []
    live_out_toks: List[int] = []
    enriched_live = 0
    saved_sum = 0
    bloat_sum = 0
    raw_c_sum = 0
    comp_c_sum = 0

    for r in rows:
        rt = str(r["route"])
        routes[rt] = routes.get(rt, 0) + 1
        pt = int(r["api_prompt_tokens"] or 0)
        ot = int(r["api_out_tokens"] or 0)
        ct = int(r["ctx_tokens_est"] or 0)
        route_prompt_sums[rt] = route_prompt_sums.get(rt, 0) + pt
        route_out_sums[rt] = route_out_sums.get(rt, 0) + ot
        if pt == 0:
            zero_api += 1
        if "live" in rt:
            live_prompt_toks.append(pt)
            live_out_toks.append(ot)
            if ct > 0:
                enriched_live += 1
        prompt_toks.append(pt)
        out_toks.append(ot)
        ctx_toks.append(ct)
        saved_sum += int(r["saved_tokens_est"] or 0)
        bloat_sum += int(r["bloat_flag"] or 0)
        raw_c_sum += int(r["raw_chars"] or 0)
        comp_c_sum += int(r["compact_chars"] or 0)

    per_route_avg: Dict[str, Dict[str, float]] = {}
    for rt, cnt in routes.items():
        per_route_avg[rt] = {
            "count": float(cnt),
            "avg_prompt_tokens": round(route_prompt_sums[rt] / cnt, 2),
            "avg_out_tokens": round(route_out_sums[rt] / cnt, 2),
        }

    avg_lp = round(sum(live_prompt_toks) / len(live_prompt_toks), 2) if live_prompt_toks else 0.0
    avg_lo = round(sum(live_out_toks) / len(live_out_toks), 2) if live_out_toks else 0.0
    comp_ratio = round((comp_c_sum / raw_c_sum), 3) if raw_c_sum > 0 else 1.0

    return {
        "total_turns": total_turns,
        "zero_api_turns": zero_api,
        "zero_api_pct": round((zero_api / total_turns) * 100.0, 1),
        "avg_ctx_tokens": round(sum(ctx_toks) / total_turns, 2),
        "avg_api_prompt_tokens": round(sum(prompt_toks) / total_turns, 2),
        "max_api_prompt_tokens": max(prompt_toks),
        "avg_api_out_tokens": round(sum(out_toks) / total_turns, 2),
        "live_calls": len(live_prompt_toks),
        "enriched_live_calls": enriched_live,
        "avg_live_prompt_tokens": avg_lp,
        "avg_live_out_tokens": avg_lo,
        "avg_live_roundtrip_tokens": round(avg_lp + avg_lo, 2),
        "total_saved_tokens_est": saved_sum,
        "avg_saved_tokens_est": round(saved_sum / total_turns, 1),
        "char_compaction_ratio": comp_ratio,
        "total_bloat_flags": bloat_sum,
        "routes": routes,
        "per_route_avg": per_route_avg,
        "db_counts": {
            "long_term_notes": notes_cnt,
            "observations": obs_cnt,
            "code_symbols": sym_cnt,
            "local_patterns": pat_cnt,
            "working_memory": wm_cnt,
        },
    }


def summarize_harness_health(db_path: str = m1.DB_PATH) -> Dict[str, Any]:
    st = compute_stats(db_path=db_path)
    conn = m1.connect_db(db_path)
    cp_cnt = 0
    try:
        cp_cnt = conn.execute("SELECT COUNT(*) AS c FROM session_checkpoints").fetchone()["c"]
    except Exception:
        cp_cnt = 0
    conn.close()
    drafts_dir = os.path.expanduser("~/Gemini/groupmanager/staged_drafts")
    draft_cnt = len(os.listdir(drafts_dir)) if os.path.isdir(drafts_dir) else 0
    return {
        "api_tokens_used": 0,
        "total_turns": st.get("total_turns", 0),
        "zero_api_pct": st.get("zero_api_pct", 0.0),
        "total_bloat_flags": st.get("total_bloat_flags", 0),
        "avg_live_prompt_tokens": st.get("avg_live_prompt_tokens", 0.0),
        "checkpoints": cp_cnt,
        "staged_drafts": draft_cnt,
        "db_counts": st.get("db_counts", {}),
    }


def evaluate_pre_stress_readiness(db_path: str = m1.DB_PATH) -> Dict[str, Any]:
    st = compute_stats(db_path=db_path)
    mem_avail_kb = 0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    mem_avail_kb = int(ln.split()[1])
                    break
    except Exception:
        mem_avail_kb = 0
    conn = m1.connect_db(db_path)
    ic = "unknown"
    try:
        ic = conn.execute("PRAGMA integrity_check;").fetchone()[0]
    except Exception as e:
        ic = str(e)
    conn.close()
    checks = {
        "sqlite_integrity_ok": ic == "ok",
        "zero_api_pct_ge_50": float(st.get("zero_api_pct", 0.0)) >= 50.0,
        "avg_live_prompt_le_110": float(st.get("avg_live_prompt_tokens", 999.0)) <= 110.0,
        "bloat_flags_le_2": int(st.get("total_bloat_flags", 99)) <= 2,
        "mem_available_ge_250mb": mem_avail_kb >= 250000,
    }
    passed = sum(1 for v in checks.values() if v)
    return {
        "api_tokens_used": 0,
        "ready_for_stress": all(checks.values()),
        "score": f"{passed}/{len(checks)}",
        "mem_available_kb": mem_avail_kb,
        "checks": checks,
    }
