import datetime
import json
import os
import time
from typing import Any, Dict, List, Optional

USAGE_LOG = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'logs', 'usage.jsonl')


def estimate_tokens_from_chars(chars: int) -> int:
    if chars <= 0:
        return 0
    return max(1, (chars + 3) // 4)


def log_token_event(
    mode: str,
    model: str,
    raw_in_chars: int,
    compact_in_chars: int,
    sys_index_chars: int,
    out_chars: int,
    note_hops: int = 0,
    usage: Optional[Dict[str, Any]] = None,
) -> None:
    os.makedirs(os.path.dirname(USAGE_LOG), exist_ok=True)
    u = usage or {}
    prompt_tok = int(u.get("promptTokenCount", 0) or 0)
    out_tok = int(u.get("candidatesTokenCount", 0) or 0)
    total_tok = int(u.get("totalTokenCount", 0) or (prompt_tok + out_tok))
    est_raw_in_tok = estimate_tokens_from_chars(raw_in_chars)
    est_compact_in_tok = estimate_tokens_from_chars(compact_in_chars)
    est_saved_tok = max(0, est_raw_in_tok - est_compact_in_tok)

    now = int(time.time())
    day_str = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d")

    rec = {
        "ts": now,
        "day": day_str,
        "mode": mode,
        "model": model,
        "raw_in_chars": raw_in_chars,
        "compact_in_chars": compact_in_chars,
        "sys_index_chars": sys_index_chars,
        "out_chars": out_chars,
        "note_hops": note_hops,
        "est_raw_in_tokens": est_raw_in_tok,
        "est_compact_in_tokens": est_compact_in_tok,
        "est_saved_tokens": est_saved_tok,
        "prompt_tokens": prompt_tok,
        "out_tokens": out_tok,
        "total_tokens": total_tok,
    }
    with open(USAGE_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")


def load_records() -> List[Dict[str, Any]]:
    if not os.path.isfile(USAGE_LOG):
        return []
    out = []
    with open(USAGE_LOG, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            try:
                out.append(json.loads(s))
            except Exception:
                continue
    return out


def _agg_subset(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
    calls = len(recs)
    live_calls = sum(1 for r in recs if r.get("mode") == "live_gemini")
    cached_calls = sum(1 for r in recs if r.get("mode") == "cached")
    prompt_tok = sum(int(r.get("prompt_tokens", (r.get("usage") or {}).get("promptTokenCount", 0)) or 0) for r in recs)
    out_tok = sum(int(r.get("out_tokens", (r.get("usage") or {}).get("candidatesTokenCount", 0)) or 0) for r in recs)
    total_tok = sum(int(r.get("total_tokens", (r.get("usage") or {}).get("totalTokenCount", 0)) or 0) for r in recs)
    est_saved = sum(int(r.get("est_saved_tokens", 0) or 0) for r in recs)
    raw_c = sum(int(r.get("raw_in_chars", r.get("prompt_chars", 0)) or 0) for r in recs)
    comp_c = sum(int(r.get("compact_in_chars", r.get("prompt_chars", 0)) or 0) for r in recs)
    return {
        "calls": calls,
        "live_calls": live_calls,
        "cached_calls": cached_calls,
        "prompt_tokens": prompt_tok,
        "out_tokens": out_tok,
        "total_tokens": total_tok,
        "est_saved_tokens": est_saved,
        "raw_in_chars": raw_c,
        "compacted_in_chars": comp_c,
    }


def summarize_basic() -> Dict[str, Any]:
    b = _agg_subset(load_records())
    return {k: b[k] for k in ("calls", "live_calls", "cached_calls", "prompt_tokens", "out_tokens", "total_tokens", "est_saved_tokens")}


def _savings_examples(recs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    examples = []
    for r in reversed(recs):
        rc = int(r.get("raw_in_chars", 0) or 0)
        cc = int(r.get("compact_in_chars", 0) or 0)
        st = int(r.get("est_saved_tokens", 0) or 0)
        if rc > 0 or st > 0:
            examples.append({
                "mode": r.get("mode", "unknown"),
                "raw_chars": rc,
                "compacted_chars": cc,
                "est_saved_tokens": st,
                "api_total_tokens": int(r.get("total_tokens", 0) or 0),
            })
        if len(examples) >= 3:
            break
    if not examples:
        examples.append({
            "example": "sample_compaction",
            "raw_prompt": "Please could you kindly just list all files in ~/Desktop in order to check?",
            "compacted": "could you list all files in ~/Desktop to check?",
            "est_saved_tokens": 4,
        })
    return examples


def summarize_advanced(session_calls: int = 0) -> Dict[str, Any]:
    recs = load_records()
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    today_recs = [
        r for r in recs
        if (r.get("day") or datetime.datetime.fromtimestamp(int(r.get("ts", 0) or 0)).strftime("%Y-%m-%d")) == today
    ]
    recent_recs = recs[-max(1, session_calls):] if session_calls > 0 else recs[-6:]

    all_time = _agg_subset(recs)
    today_stats = _agg_subset(today_recs)
    recent_stats = _agg_subset(recent_recs)

    total_raw_chars = all_time["raw_in_chars"]
    total_compact_chars = all_time["compacted_in_chars"]
    total_sys_chars = sum(int(r.get("sys_index_chars", 0) or 0) for r in recs)
    total_out_chars = sum(int(r.get("out_chars", 0) or 0) for r in recs)
    total_hops = sum(int(r.get("note_hops", 0) or 0) for r in recs)
    ratio = round((total_compact_chars / total_raw_chars), 3) if total_raw_chars > 0 else 1.0

    return {
        "total": all_time,
        "today": {"date": today, **today_stats},
        "recent_session": {"calls_in_window": len(recent_recs), **recent_stats},
        "breakdown": {
            "compression_ratio": ratio,
            "system_index_chars": total_sys_chars,
            "output_chars": total_out_chars,
            "note_hops": total_hops,
        },
        "token_saving_examples": _savings_examples(recs),
    }
