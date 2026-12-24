"""Shared offline error/traceback/regression/test cue rules (no neural LLMs)."""
from __future__ import annotations

import re
from typing import Any

# (rule_id, intent, regex, weight)
ERROR_HINT_RULES: tuple[tuple[str, str, str, float], ...] = (
    ("tb_header", "diagnose_error", r"traceback\s*\(most recent call last\):", 2.5),
    ("py_exc", "diagnose_error",
     r"\b(?:syntax|indentation|name|type|value|key|attribute|index|import|modulenotfound|"
     r"filenotfound|permission|zerodivision|assertion|runtime|memory|recursion|timeout|"
     r"unicode\w*|jsondecode|os|io)(?:error|expired|exception)\b"
     r"|\bsqlite3\.\w*error\b|\bzlib\.error\b", 2.0),
    ("exit_rc", "diagnose_error",
     r"\brc\s*=\s*(?:[1-9]\d*)\b|\bexit(?:\s+code)?\s*[:=]?\s*[1-9]\d*\b", 1.8),
    ("diag_verb", "diagnose_error",
     r"\b(?:diagnose|root\s*cause|why\s+(?:did|does|is)\b.{0,40}\b(?:fail|crash|break|timeout|error))\b", 1.6),
    ("regression_cue", "fix_regression",
     r"\b(?:regression|broken\s+after|used\s+to\s+pass|started\s+failing)\b", 2.2),
    ("fix_fail_cue", "fix_regression",
     r"\bfix\s+(?:the\s+)?(?:bug|fail(?:ure|ing)|crash|error|typo|regression)\b", 2.1),
    ("test_cue", "add_tests",
     r"\b(?:add|write|create|generate)\s+(?:unit\s+|companion\s+)?tests?\b|\btest\s+coverage\b", 2.0),
)
_COMPILED = tuple((rid, it, re.compile(pat, re.I), w) for rid, it, pat, w in ERROR_HINT_RULES)
_NEG_RE = re.compile(
    r"\b(?:without\s+touching|do\s+not\s+touch|don't\s+touch|leave\s+untouched|no\s+edits?\s+to)\s+([a-z0-9_./:-]+)",
    re.I,
)
_RO_RE = re.compile(r"\bread[- ]?only\b|\bno\s+writes?\b|\bdry[- ]?run\b", re.I)
_TIE_ORDER = ("diagnose_error", "fix_regression", "add_tests")
GENERIC_INTENTS = frozenset((None, "", "unknown", "explain", "query", "chat"))


def classify_error_cue(text: str) -> dict[str, Any]:
    raw = str(text or "")
    rules: list[str] = []
    snips: dict[str, str] = {}
    scores: dict[str, float] = {}
    for rid, it, rx, w in _COMPILED:
        m = rx.search(raw)
        if m:
            rules.append(rid)
            snips[rid] = m.group(0)[:60]
            scores[it] = round(scores.get(it, 0.0) + w, 2)
    negs = [m.group(1) for m in _NEG_RE.finditer(raw)]
    ro = bool(_RO_RE.search(raw) or negs)
    if not scores:
        return {
            "matched": False, "intent": None, "rule": None, "rules": [],
            "scores": {}, "snips": {}, "is_traceback": False,
            "is_error": False, "negations": negs, "prefers_readonly": ro,
        }
    best = max(scores.items(), key=lambda kv: (kv[1], -_TIE_ORDER.index(kv[0])))[0]
    top_rule = next(rid for rid, it, _, _ in _COMPILED if it == best and rid in rules)
    is_tb = "tb_header" in rules
    is_err = any(r in rules for r in ("tb_header", "py_exc", "exit_rc", "diag_verb"))
    return {
        "matched": True, "intent": best, "rule": top_rule, "rules": rules,
        "scores": scores, "snips": snips, "is_traceback": is_tb,
        "is_error": is_err, "negations": negs, "prefers_readonly": ro,
    }


def is_error_text(text: str) -> bool:
    return bool(classify_error_cue(text)["is_error"])


def should_override_intent(base_intent: str | None, cue: dict[str, Any] | None) -> tuple[str, str]:
    base = str(base_intent or "unknown")
    if cue and cue.get("matched") and base_intent in GENERIC_INTENTS:
        return str(cue["intent"]), "grammar_error_hints_v1"
    return base, "grammar_base"
