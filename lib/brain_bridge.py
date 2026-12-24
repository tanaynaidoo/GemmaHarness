"""Unified internal bridge wiring GemmaHarness v2 modules (grammar + diag + KB + think + approvals)."""
from __future__ import annotations
import re, uuid
from pathlib import Path
from typing import Any
import approval_queue as aq, cycle_engine as eng, error_diagnoser as diag
import grammar as gram, knowledge_kb as kb, thinking_center as think, engine_config as cfg

_ERR_HINT_RE = re.compile(
    r"(traceback|syntaxerror|indentationerror|modulenotfounderror|importerror|assertionerror|"
    r"filenotfounderror|permissionerror|timed out|rc=124|operationalerror|integrityerror|"
    r"seal mismatch|anchor not found|multiple anchor|frozen g1)", re.I,
)

def analyze_prompt(prompt: str, root: Path | None = None, sync_graph: bool = False) -> dict[str, Any]:
    rp = cfg.repo_root(root); raw = str(prompt or "").strip()
    frame = gram.extract_frame(raw, root=rp)
    diagnosis = diag.classify_error(raw, stage="prompt_auto", root=rp) if _ERR_HINT_RE.search(raw) else None
    pkt = think.think(raw, root=rp, sync_graph=sync_graph)
    kb_hits = kb.lookup_knowledge(raw, root=rp, limit=3)
    import error_hints as _eh
    gram_intent = frame["intent"]
    cue = frame.get("error_cue") or _eh.classify_error_cue(raw)
    diag_hit = bool(diagnosis and diagnosis.get("error_class") not in (None, "unknown_error"))
    if diag_hit and gram_intent in ("explain", "unknown", ""):
        eff_intent, i_src = "diagnose_error", "bridge_diag_fallback"
    else:
        eff_intent, i_src = gram_intent, frame.get("intent_source", "grammar_base")
    app_need = bool(frame["approval_gate"]["required"] or pkt.get("requires_approval"))
    return {
        "engine": cfg.ENGINE_ID,
        "engine_rev": eng.ENGINE_REV,
        "prompt": raw,
        "intent": eff_intent,
        "grammar_intent": gram_intent,
        "intent_source": i_src,
        "error_cue": cue,
        "risk_tier": frame["risk_tier"],
        "approval_needed": app_need,
        "frame": frame,
        "diagnosis": diagnosis,
        "knowledge": kb_hits.get("howtos", []),
        "thought_id": pkt.get("thought_id"),
        "confidence": pkt.get("confidence"),
        "recommended_patterns": frame.get("recommended_patterns", []),
        "trace": list(frame.get("trace", []))[:12],
    }

def plan_and_queue_cycle(goal: str, steps: list[dict[str, Any]] | None = None,
                         root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    pre = cfg.guard_v1_and_g1(rp)
    plan = eng.plan_cycle(goal, steps=steps, root=rp)
    if not pre.get("ok"):
        return {"ok": False, "status": "BLOCKED_PREFLIGHT", "preflight": pre, "plan": plan, "queued": []}
    run_id = f"q2_{uuid.uuid4().hex[:10]}"
    queued, blocked = [], []
    for s in plan["steps"]:
        tgt = str(s.get("target") or "")
        if s["writes_code"] and ("gharness.py" in tgt or re.search(r"(^|/)p3_", tgt)):
            blocked.append({"seq": s["seq"], "target": tgt, "reason": "protected_g1_or_sealed_v1"})
            continue
        if s["writes_code"]:
            q = aq.enqueue(run_id, s["seq"], s["action"], tgt,
                           f"goal={goal[:80]} writes_code=True",
                           rollback_rule=s["rollback_rule"], payload=s, root=rp)
            queued.append(q)
    st = "BLOCKED_PROTECTED" if blocked else ("AWAITING_APPROVAL" if queued else "READY_READONLY")
    return {"ok": not blocked, "status": st, "run_id": run_id, "preflight": pre,
            "plan": plan, "queued": queued, "blocked": blocked}
