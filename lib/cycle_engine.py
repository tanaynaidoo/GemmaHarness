"""Cycle 2.0 state-machine runner: DAG depends_on, timeout_s, stop_on_fail & approval_queue."""
import time, uuid
import brain_db as db, cycle_exec as cx, dag as dag
import error_diagnoser as diag_mod, error_seeds as es, engine_config as cfg

ENGINE_REV = "2.0.32"
plan_cycle = cx.plan_cycle
DEFAULT_READONLY_STEPS = cx.DEFAULT_READONLY_STEPS

def _row(s, st, cf, dt):
    return {"seq": int(s["seq"]), "action": s["action"], "target": s["target"], "status": st, "confidence_after": cf, "detail": dt}

def _save(rp, rid, goal, mode, status, conf, plan, pre, trans, rows, imps, retries, extra=None):
    tr = {"engine": cfg.ENGINE_ID, "engine_rev": ENGINE_REV, "run_id": rid, "goal": goal, "mode": mode,
          "status": status, "confidence": conf, "plan": plan, "preflight": pre, "transitions": trans,
          "steps": rows, "impasses": imps, "total_retries": retries}
    if extra: tr.update(extra)
    tr["transcript_path"] = str(cx.save_run(rp, rid, goal, mode, status, conf, tr, rows))
    return tr

def run_cycle(goal="cycle v2 self-check", steps=None, executor=None, max_retries=2, approval_granted=False, mode="cycle_v2", root=None):
    rp = cfg.repo_root(root); es.ensure_error_kb(rp)
    rid = f"c2_{uuid.uuid4().hex[:10]}"; plan = cx.plan_cycle(goal, steps=steps, root=rp)
    plan["steps"] = dag.normalize_steps(plan["steps"], steps)
    conf, trans, pre = 0.70, ["plan", "dry_run_preflight"], cfg.guard_v1_and_g1(rp)
    if not pre.get("ok"):
        conf = round(max(0.05, conf - 0.35), 3); trans.append("impasse:preflight_blocked")
        imp = diag_mod.diagnose_and_record(f"seal mismatch / frozen g1 bad={pre.get('v1_bad')}", stage="preflight", target="config/core_manifest.json", attempted_playbook="dry_run_preflight", root=rp)
        return _save(rp, rid, goal, mode, "BLOCKED_PREFLIGHT", conf, plan, pre, trans, [], [imp], 0)
    ordered, cyc = dag.topo_order(plan["steps"])
    if cyc:
        trans.append(f"dag_cycle:{cyc}")
        return _save(rp, rid, goal, mode, "BLOCKED_DAG_CYCLE", 0.2, plan, pre, trans, [], [], 0, {"cycle_nodes": cyc})
    ex = executor if executor is not None else (lambda st, stg, ctx: cx.builtin_readonly(st, stg, rp, pre=pre))
    rows, imps, retries, overall, failed = [], [], 0, "PASS", set()
    for s in ordered:
        seq = int(s["seq"]); bd = [d for d in s["depends_on"] if d in failed]
        if bd:
            failed.add(seq); trans.append(f"s{seq}:skip_dep_failed({bd})")
            rows.append(_row(s, "SKIPPED_DEP_FAILED", conf, {"depends_on": bd}))
            if overall == "PASS": overall = "PARTIAL_FAIL"
            continue
        if s["writes_code"] and not approval_granted:
            trans.append(f"s{seq}:awaiting_approval")
            rows.append(_row(s, "AWAITING_APPROVAL", conf, {"reason": "writes_code requires approval", "rollback_rule": s["rollback_rule"]}))
            overall = "AWAITING_APPROVAL"; break
        tried, strat, att, ok, lerr, ld, lout, bapp = [], s["strategy"], 0, False, "", None, {}, None
        tmo = float(s.get("timeout_s", 12.0))
        while att <= max_retries:
            if strat in tried: trans.append(f"s{seq}:no_new_strategy"); break
            tried.append(strat); att += 1; trans.append(f"s{seq}:execute({strat})")
            t0 = time.monotonic()
            try: ok, msg, out = ex(s, strat, {"root": rp, "run_id": rid, "attempt": att, "timeout_s": tmo})
            except Exception as exc: ok, msg, out = False, f"{type(exc).__name__}: {exc}", {}
            dt = time.monotonic() - t0
            if ok and dt > tmo: ok, msg = False, f"TimeoutExpired: step exceeded {tmo:.2f}s (took {dt:.2f}s)"
            lout = out if isinstance(out, dict) else {"result": out}; trans.append(f"s{seq}:verify_gate({'pass' if ok else 'fail'})")
            if ok: conf = round(min(1.0, conf + 0.06), 3); break
            lerr = str(msg or "step failed"); ld = diag_mod.classify_error(lerr, stage=f"step:{s['action']}", target=s["target"], root=rp)
            conf = round(max(0.05, conf - float(ld["penalty"])), 3); trans.append(f"s{seq}:diagnose({ld['error_class']})")
            if not ld["retryable"] or att > max_retries: break
            cand = ld["recovery_candidates"][1]
            if cand.get("requires_approval") and not approval_granted:
                bapp = cand["action"]; trans.append(f"s{seq}:retry_awaiting_approval({bapp})"); break
            if cand["action"] in tried: break
            strat = cand["action"]; retries += 1; trans.append(f"s{seq}:retry_alt({strat})")
        if ok:
            rows.append(_row(s, "PASS", conf, {"tried_strategies": tried, "attempts": att, "output": lout, "depends_on": s["depends_on"]}))
        elif bapp:
            rows.append(_row(s, "AWAITING_APPROVAL", conf, {"tried_strategies": tried, "pending_retry": bapp, "error_class": ld["error_class"] if ld else "unknown_error"}))
            overall = "AWAITING_APPROVAL"; break
        else:
            failed.add(seq); conf = round(max(0.05, conf - 0.18), 3); trans.append(f"s{seq}:impasse_escalate")
            imp = diag_mod.diagnose_and_record(lerr or f"failed {s['action']}", stage=f"step:{s['action']}", target=s["target"], attempted_playbook=",".join(tried), root=rp)
            imps.append(imp); overall = "IMPASSE"
            rows.append(_row(s, "IMPASSE", conf, {"tried_strategies": tried, "attempts": att, "error_class": ld["error_class"] if ld else "unknown_error", "error": lerr[:240], "proposed_system": imp["proposed_system"]}))
            if s.get("stop_on_fail", True): break
    return _save(rp, rid, goal, mode, overall, conf, plan, pre, trans, rows, imps, retries)

def execute_approved_run(run_id, executor=None, root=None):
    return dag.execute_approved_run(run_id, run_cycle, executor=executor, root=root)

def list_cycles(limit=10, root=None):
    with db.connect(cfg.repo_root(root)) as c:
        return [dict(r) for r in c.execute("SELECT run_id,created_at,goal,mode,status,confidence,summary_json FROM cycle_runs ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()]
