"""Clause/slot grammar & semantic frame expander over brain.sqlite (fast read path)."""
from __future__ import annotations
import re
from pathlib import Path
from typing import Any
import brain_db as db, error_seeds as es, nl_parser as nlp, engine_config as cfg

_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:;|\bthen\b|\band then\b|\bafter that\b|\band also\b)\s*", re.I)
_COND_RE = [
    ("if_fail", re.compile(r"\bif\s+([^,.;]+?)\s+fails?\b", re.I)),
    ("before_edit", re.compile(r"\bbefore\s+([^,.;]+)", re.I)),
    ("only_when", re.compile(r"\bonly\s+(?:when|if)\s+([^,.;]+)", re.I)),
]
_VERB_MAP = {"gap_audit":"audit","review":"inspect","plan":"plan","propose":"propose","explain":"explain","maintain_db":"maintain","fix":"repair","develop":"build","status":"report"}
_VERIFY_MAP = {"gap_audit":"read_only_report","review":"seal_check","plan":"read_only_report","propose":"read_only_report","explain":"read_only_report","maintain_db":"db_integrity","fix":"test_suite","develop":"ast_check","status":"seal_check"}
_PATTERN_HINTS = {
    "frozen_g1_guard": ("g1","gharness","frozen"), "seal_manifest_check": ("seal","v1","p3_","manifest"),
    "sqlite_wal_tx": ("sqlite","db","brain","table","schema","query"), "ast_verify_gate": ("ast","syntax","py_compile","build","implement","module"),
    "anchor_patch_single": ("patch","edit","replace","fix","repair"), "subprocess_split_15s": ("timeout","15s","slow","batch","suite","test"),
    "bounded_retry": ("retry","cycle","recover","fails"), "impasse_escalate": ("impasse","escalate","gap"),
    "read_only_preflight": ("audit","plan","dry run","read only","preflight"), "idempotent_seed": ("seed","migrate","ddl","schema","taxonomy"),
}

def _match_symbols(raw: str, con) -> list[str]:
    toks = {t for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", raw)}
    if not toks: return []
    known = {r["symbol"] for r in con.execute("SELECT DISTINCT symbol FROM repo_symbols").fetchall()}
    return sorted(toks & known)[:8]

def _extract_object(low: str, verb: str) -> str:
    clean = re.sub(r"\b(without|don't|do not)\b.*$", "", low).strip()
    clean = re.sub(r"^(?:please\s+)?(?:can you\s+)?", "", clean).strip()
    if clean.startswith(verb): clean = clean[len(verb):].strip()
    words = [w for w in re.findall(r"[a-z0-9_./-]+", clean) if w not in {"the","a","an","to","for","of","in","on","my","our"}][:5]
    return " ".join(words) or "harness"

def _match_patterns(low: str, con) -> list[str]:
    picks = [pid for pid, kws in _PATTERN_HINTS.items() if any(k in low for k in kws)]
    if not picks: return []
    ph = ",".join("?" for _ in picks)
    valid = {r["pattern_id"] for r in con.execute(f"SELECT pattern_id FROM coding_patterns WHERE pattern_id IN ({ph})", picks).fetchall()}
    return [p for p in picks if p in valid][:5]

def extract_frame(prompt: str, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); es.ensure_error_kb(rp)
    parsed = nlp.parse_prompt(prompt, root=rp)
    raw = str(prompt or "").strip(); low = raw.lower(); intent = parsed["intent"]
    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(raw) if c.strip()]
    conds = [{"kind": k, "text": m.group(1).strip()} for k, cre in _COND_RE if (m := cre.search(raw))]
    verb = _VERB_MAP.get(intent, intent); obj = _extract_object(low, verb)
    files = list(parsed.get("target_files") or [])
    cons = list(parsed.get("constraints") or []); negs = list(parsed.get("negations") or [])
    with db.connect(rp) as con:
        syms = _match_symbols(raw, con); pats = _match_patterns(low, con)
    touches_g1 = any("gharness.py" in f for f in files) or ("g1" in low and intent in ("fix","develop") and "forbid_g1" not in cons)
    touches_v1 = any(re.search(r"(^|/)p3_", f) for f in files)
    risk, app_req = parsed["risk_level"], bool(parsed["requires_approval"])
    app_reason = f"intent={intent} modifies state" if app_req else "read_only_safe"
    if touches_g1 and "forbid_g1" in cons: risk, app_req, app_reason = "blocked_g1", True, "Frozen G1 prohibited by constraint"
    elif touches_g1: risk, app_req, app_reason = "blocked_g1", True, "Target touches Frozen G1 (bin/gharness.py)"
    elif touches_v1: risk, app_req, app_reason = "high", True, "Target touches sealed Cycle v1 (p3_*)"
    exp_verify = _VERIFY_MAP.get(intent, "read_only_report")
    if "test" in low or "pytest" in low or "suite" in low: exp_verify = "test_suite"
    elif "seal" in low or "manifest" in low: exp_verify = "seal_check"
    elif "integrity" in low or "vacuum" in low: exp_verify = "db_integrity"
    trace = list(parsed.get("match_trace") or [])
    trace.append(f"grammar:clauses={len(clauses)} verb={verb} verify={exp_verify} risk={risk}")
    if syms: trace.append(f"sqlite:repo_symbols matched={syms}")
    if pats: trace.append(f"sqlite:coding_patterns matched={pats}")
    return {"engine": cfg.ENGINE_ID, "prompt": raw, "intent": intent, "secondary_intents": parsed.get("secondary_intents", []),
            "confidence": parsed["confidence"], "verb": verb, "object": obj, "clauses": clauses, "multi_step": len(clauses) > 1,
            "target_files": files, "target_symbols": syms, "constraints": cons, "negations": negs, "conditions": conds,
            "expected_verify": exp_verify, "risk_tier": risk, "recommended_patterns": pats,
            "approval_gate": {"required": app_req, "reason": app_reason}, "trace": trace[:24]}


# B35_UNIFIED_GRAMMAR
_extract_frame_b35_base = extract_frame
def extract_frame(text, *args, **kwargs):
    fr = _extract_frame_b35_base(text, *args, **kwargs)
    if not isinstance(fr, dict):
        return fr
    import error_hints as _eh
    cue = _eh.classify_error_cue(text)
    base_it = fr.get('intent')
    new_it, src_tag = _eh.should_override_intent(base_it, cue)
    fr['error_cue'] = cue
    fr['intent_source'] = src_tag
    if new_it != (base_it or 'unknown'):
        fr['base_intent'] = base_it
        fr['intent'] = new_it
    return fr
