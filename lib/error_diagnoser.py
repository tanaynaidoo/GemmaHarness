"""Deterministic error diagnoser & recovery-playbook matcher (fast, honest, per-candidate approval)."""
from __future__ import annotations
import json, re
from pathlib import Path
from typing import Any
import brain_db as db, error_seeds as es, engine_config as cfg

_SEV_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
_FILE_RE = re.compile(r'([A-Za-z0-9_./-]+\.py)(?::(\d+)|",\s*line\s+(\d+))?')
_SYM_RE = re.compile(r"(?:cannot import name|no attribute|name)\s+['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]")
_MUTATING_WORDS = ("patch", "rewrite", "restore", "migration", "ddl", "approval", "delete", "remove")
_READONLY_WORDS = ("report", "check", "localize", "verify", "inspect", "escalate", "capture", "split", "in_process", "read_only")

def _needs_approval(action: str) -> bool:
    low = action.lower()
    if any(w in low for w in _MUTATING_WORDS):
        return True
    if any(w in low for w in _READONLY_WORDS):
        return False
    return False

def _extract_evidence(text: str) -> dict[str, Any]:
    m = _FILE_RE.search(text); ms = _SYM_RE.search(text)
    return {"file": m.group(1) if m else "", "line_no": int((m.group(2) or m.group(3)) or 0) if m else 0, "symbol": ms.group(1) if ms else ""}

def _lookup_howto(con, howto_id: str) -> tuple[dict[str, Any] | None, list[str]]:
    tabs = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "howtos" not in tabs:
        return None, []
    row = con.execute("SELECT * FROM howtos WHERE howto_id=?", (howto_id,)).fetchone()
    if not row:
        return None, []
    hd = dict(row)
    gotchas = []
    if "topics" in tabs:
        tr = con.execute("SELECT gotchas_json FROM topics WHERE topic_id=?", (hd["topic_id"],)).fetchone()
        gotchas = json.loads(tr["gotchas_json"]) if tr else []
    return {"howto_id": hd["howto_id"], "title": hd["title"], "steps": json.loads(hd["steps_json"]),
            "verify_cmd": hd["verify_cmd"], "pitfalls": json.loads(hd["pitfalls_json"]), "risk_level": hd["risk_level"]}, gotchas

def classify_error(text: str, returncode: int | None = None, stage: str = "exec",
                   target: str = "", root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    es.ensure_error_kb(rp)
    raw = str(text or ""); low = raw.lower()
    if returncode == 124 and "rc=124" not in low:
        low = f"{low} rc=124"
    ev = _extract_evidence(raw); eff_target = target or ev["file"] or stage
    with db.connect(rp) as con:
        sigs = [dict(r) for r in con.execute("SELECT * FROM error_signatures").fetchall()]
        scored = []
        for s in sigs:
            hits, first_pat = 0, ""
            for p in json.loads(s["regex_patterns_json"]):
                if re.search(p, low):
                    hits += 1
                    if not first_pat: first_pat = p
            if hits > 0:
                scored.append((hits, _SEV_RANK.get(s["severity"], 1), first_pat, s))
        if scored:
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            hit_cnt, _, pat, best = scored[0]
            ht, gotchas = _lookup_howto(con, best["howto_id"])
            err_cls, severity, retryable = best["error_class"], best["severity"], bool(best["retryable"])
            penalty, root_cause = float(best["base_conf_penalty"]), best["root_cause_template"]
            primary, alt, prop_sys = best["default_recovery_action"], best["alt_strategy"], best["proposed_system"]
            conf_after = round(max(0.05, 0.90 - penalty), 3)
            trace = [f"sqlite:error_signatures[{err_cls}] hits={hit_cnt} pat={pat}"]
            if ht: trace.append(f"sqlite:howtos[{ht['howto_id']}]")
        else:
            ht, gotchas = None, []
            err_cls, severity, retryable, penalty, conf_after = "unknown_error", "medium", False, 0.25, 0.35
            root_cause = "No canonical error_signatures regex matched; inspect raw output honestly."
            primary, alt, prop_sys = "capture_raw_evidence", "escalate_human_review", "new_error_signature_needed"
            trace = ["sqlite:error_signatures:NO_MATCH"]
    return {
        "engine": cfg.ENGINE_ID, "error_class": err_cls, "severity": severity, "stage": stage,
        "target": eff_target, "returncode": returncode, "retryable": retryable, "root_cause": root_cause,
        "evidence": ev, "raw_excerpt": raw[:320], "confidence_after": conf_after, "penalty": penalty,
        "recovery_candidates": [
            {"rank": 1, "action": primary, "kind": "primary", "requires_approval": _needs_approval(primary)},
            {"rank": 2, "action": alt, "kind": "alt_strategy", "requires_approval": _needs_approval(alt)},
        ],
        "proposed_system": prop_sys, "howto": ht, "gotchas": gotchas, "trace": trace,
    }

def diagnose_and_record(text: str, returncode: int | None = None, stage: str = "exec",
                        target: str = "", attempted_playbook: str = "none", root: Path | None = None) -> dict[str, Any]:
    import feedback_loop as _fbl
    diag = classify_error(text, returncode=returncode, stage=stage, target=target, root=root)
    diag["impasse"] = _fbl.record_impasse(signature=diag.get('error_class', 'unknown'), stage=stage, error_class=diag["error_class"], target=diag["target"],
                                         evidence=diag["raw_excerpt"], attempted_playbook=attempted_playbook,
                                         confidence_after=diag["confidence_after"], proposed_system=diag["proposed_system"], root=root)
    return diag
