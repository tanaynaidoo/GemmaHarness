"""Read-only end-to-end offline LLM dry-run pipeline (zero mutations)."""
import time
import brain_bridge as br, dag as dag, diff_exec as dex
import error_hints as eh, engine_config as cfg

def dry_run_pipeline(prompt, preview_edits=None, root=None):
    rp = cfg.repo_root(root)
    t0 = time.monotonic()
    stages = []
    # 1. Deterministic cue classification
    ts = time.monotonic()
    cue = eh.classify_error_cue(prompt)
    stages.append({"stage": "error_hints", "ms": round((time.monotonic()-ts)*1000, 2),
                   "matched": cue["matched"], "intent": cue["intent"], "rules": cue["rules"]})
    # 2. Full unified bridge (grammar + diagnoser + KB + thinking)
    ts = time.monotonic()
    ana = br.analyze_prompt(prompt, root=rp)
    stages.append({"stage": "brain_bridge", "ms": round((time.monotonic()-ts)*1000, 2),
                   "intent": ana["intent"], "grammar_intent": ana.get("grammar_intent"),
                   "intent_source": ana.get("intent_source"),
                   "error_class": (ana.get("diagnosis") or {}).get("error_class"),
                   "kb_hits": len(ana.get("kb_hits") or [])})
    # 3. Sample read-only DAG plan ordering
    ts = time.monotonic()
    raw_steps = [
        {"seq": 1, "id": "inspect", "action": "inspect_target", "depends_on": []},
        {"seq": 2, "id": "diagnose", "action": "diagnose_error", "depends_on": [1]},
        {"seq": 3, "id": "preview", "action": "preview_diff", "depends_on": [2]},
        {"seq": 4, "id": "approve", "action": "await_human_approval", "depends_on": [3]},
    ]
    norm = dag.normalize_steps(raw_steps, raw_steps) if hasattr(dag, "normalize_steps") else raw_steps
    ordered = dag.topo_order(norm) if hasattr(dag, "topo_order") else norm
    seq_list = ordered[0] if isinstance(ordered, tuple) else ordered
    order_ids = [s.get("id") or s.get("action") or str(s.get("seq")) if isinstance(s, dict) else str(s) for s in seq_list]
    stages.append({"stage": "dag_plan", "ms": round((time.monotonic()-ts)*1000, 2), "order": order_ids})
    # 4. Optional read-only diff preview
    diff_plan = None
    if preview_edits:
        ts = time.monotonic()
        diff_plan = dex.plan_from_edits(preview_edits, "dry_run_preview", root=rp)
        stages.append({"stage": "diff_preview", "ms": round((time.monotonic()-ts)*1000, 2),
                       "all_ok": diff_plan["all_ok"], "files": diff_plan["file_count"],
                       "added": diff_plan["total_added"], "removed": diff_plan["total_removed"]})
    # 5. Approval gate status (read-only — never enqueues or writes)
    app_req = bool(ana.get("approval_required") or preview_edits)
    stages.append({"stage": "approval_gate", "ms": 0.0, "required": app_req, "mutated": False})
    return {
        "ok": True, "engine": cfg.ENGINE_ID, "dry_run": True, "writes_performed": 0,
        "intent": ana["intent"], "grammar_intent": ana.get("grammar_intent"),
        "intent_source": ana.get("intent_source"), "rules_fired": cue["rules"],
        "negations": cue["negations"], "diagnosis": ana.get("diagnosis"),
        "kb_hits": ana.get("kb_hits") or [], "dag_order": order_ids,
        "diff_plan": diff_plan, "approval_required": app_req,
        "stages": stages, "total_ms": round((time.monotonic()-t0)*1000, 2),
    }

def render_trace(tr):
    lines = [
        f"PIPE_DRY_RUN ok={tr['ok']} writes={tr['writes_performed']} ms={tr['total_ms']} "
        f"intent={tr['intent']} gram={tr['grammar_intent']} src={tr['intent_source']} "
        f"app_req={tr['approval_required']} rules={tr['rules_fired']}",
        f"  dag={tr['dag_order']} diag={(tr.get('diagnosis') or {}).get('error_class')} "
        f"kb_hits={len(tr.get('kb_hits') or [])} neg={tr['negations']}",
    ]
    return "\n".join(lines)
