"""Phase 3 deterministic offline natural-language coding intent & slot extractor."""
from __future__ import annotations

import re
from typing import Any

_FILE_RE = re.compile(r"(?:[\w./-]+\.(?:py|json|md|sqlite|sh|txt))")
_SYM_RE = re.compile(r"\b(?:[A-Z][A-Za-z0-9_]{2,}|[a-z_][a-z0-9_]{2,}\(\)|def\s+([a-zA-Z_][a-zA-Z0-9_]*))")
_BUDGET_RE = re.compile(r"(?:--budget\s+|\b)(\d{1,2})\s*(?:groups?|steps?|cycles?)\b", re.I)

_INTENT_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("multi_cycle", ("chain", "multi-cycle", "super-cycle", "until pass", "loop cycle")),
    ("audit", ("audit", "why", "diagnose", "impasse", "impasses", "investigate", "root cause")),
    ("repair", ("fix", "repair", "remediate", "heal", "lint", "syntax", "clean", "archive")),
    ("refactor", ("refactor", "extract", "split", "modularize", "consolidate", "dedupe")),
    ("test", ("test", "suite", "verify", "regression", "smoke", "benchmark")),
    ("scan", ("scan", "self-model", "orphans", "hubs", "health", "status")),
    ("report", ("report", "summary", "latest", "verdict")),
]


def parse_coding_intent(prompt: str) -> dict[str, Any]:
    raw = str(prompt or "").strip()
    low = raw.lower()
    scores: dict[str, int] = {}
    for intent, kws in _INTENT_RULES:
        hits = sum(1 for kw in kws if kw in low)
        if hits:
            scores[intent] = hits

    primary = "unclear"
    if scores:
        primary = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    files = sorted(set(_FILE_RE.findall(raw)))
    syms: list[str] = []
    for m in _SYM_RE.finditer(raw):
        tok = (m.group(1) or m.group(0)).rstrip("()")
        if tok not in syms and not tok.endswith(".py"):
            syms.append(tok)

    bm = _BUDGET_RE.search(raw)
    budget = max(1, min(20, int(bm.group(1)))) if bm else 6
    apply_flag = any(w in low for w in ("--apply", "apply", "fix", "repair", "execute", "run ")) and not any(
        w in low for w in ("dry-run", "dry run", "read-only", "plan only", "just plan")
    )

    ambiguities: list[str] = []
    if not raw:
        ambiguities.append("Prompt is empty; specify a coding goal, target file, or /cycle command.")
    elif primary == "unclear" and not files:
        ambiguities.append("Could not identify coding action or target files/symbols; clarify whether to scan, audit, repair, or plan a cycle.")
    elif primary in ("refactor", "repair") and not files and not syms and not any(w in low for w in ("repo", "all", "lint", "syntax", "error")):
        ambiguities.append(f"Intent '{primary}' has no specific file or symbol target; confirm target module(s) or full-repo scope.")

    confidence = 0.0 if not raw else min(0.95, 0.35 + 0.2 * scores.get(primary, 0) + (0.2 if files else 0.0) + (0.1 if syms else 0.0))
    return {
        "raw": raw,
        "intent": primary,
        "all_intents": sorted(scores.keys(), key=lambda k: -scores[k]),
        "files": files,
        "symbols": syms[:8],
        "budget_groups": budget,
        "apply": apply_flag,
        "confidence": round(confidence, 2),
        "needs_clarification": bool(ambiguities),
        "clarification_questions": ambiguities,
    }
