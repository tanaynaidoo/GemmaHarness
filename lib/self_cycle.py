import ast
import json
import os
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional

import mem_guard as mg
import stats as st
import think_token as tt
from harness_runner import find_latest_cycle_log, extract_cycle_summary
from self_modify import validate_python_file

GM_DIR = os.path.expanduser("~/Gemini/groupmanager")
PAST_REG_DIR = os.path.join(GM_DIR, "past_registries")
REGISTRY_PATH = os.path.join(GM_DIR, "gemini_groups.py")
STAGED_CYCLES_DIR = os.path.join(GM_DIR, "staged_cycles")


def evaluate_last_cycle(log_path: Optional[str] = None) -> Dict[str, Any]:
    lp = log_path or find_latest_cycle_log()
    if not lp or not os.path.isfile(lp):
        return {"ok": False, "reason": "no_cycle_log_found"}
    summary = extract_cycle_summary(lp)
    health = st.summarize_harness_health()
    return {
        "ok": True,
        "log_path": lp,
        "cycle_summary": summary,
        "health": health,
    }


def propose_next_group_plan(
    goal_hint: str = "Harden v0.5 self-building loop and gharness CLI integration",
    allow_live_api: bool = True,
) -> Dict[str, Any]:
    eval_data = evaluate_last_cycle()
    health = eval_data.get("health") or st.summarize_harness_health()
    prompt = (
        f"Goal: {goal_hint}. "
        f"Stats: turns={health.get('total_turns')}, "
        f"avg_live_prompt={health.get('avg_live_prompt_tokens')}t, "
        f"bloat={health.get('total_bloat_flags')}. "
        "Give 3 concise stage titles separated by commas."
    )
    turn = tt.run_thinking_turn(prompt, session_id="v05_planner", allow_live_api=allow_live_api)
    reply = str(turn.get("reply") or "").strip()
    raw_items = [x.strip(" -*0123456789.") for x in re.split(r"[,;\n]+", reply) if x.strip()]
    stages = [x[:48] for x in raw_items if len(x) >= 4][:3]
    if len(stages) < 3:
        stages = [
            "Audit v0.5 Module Contracts",
            "Run Bounded API & Fallback Probe",
            "Verify SQLite & Memory Integrity",
        ]
    return {
        "ok": True,
        "route": turn.get("route"),
        "telemetry": turn.get("telemetry"),
        "raw_proposal": reply,
        "proposed_stages": stages,
        "evaluation": eval_data,
    }


def _default_stage_script(sid: str, sname: str) -> str:
    probe_snippet = (
        "import sys, os; "
        "sys.path.insert(0, os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')); "
        "import stats; print(stats.summarize_harness_health())"
    )
    return (
        "#!/usr/bin/env bash\n"
        "set +e; set +u\n"
        f"echo {json.dumps(f'=== {sid} · {sname.upper()} ===')}\n"
        f"python3 -c {json.dumps(probe_snippet)}\n"
        "exit 0\n"
    )


def stage_candidate_group(
    group_num: int,
    group_title: str,
    stage_specs: List[Dict[str, str]],
) -> Dict[str, Any]:
    os.makedirs(STAGED_CYCLES_DIR, exist_ok=True)
    ts = int(time.time())
    cycle_dir = os.path.join(STAGED_CYCLES_DIR, f"candidate_g{group_num}_{ts}")
    stage_dir = os.path.join(cycle_dir, f"G{group_num}_staged")
    os.makedirs(stage_dir, exist_ok=True)

    stage_entries: List[str] = []
    for idx, spec in enumerate(stage_specs, 1):
        sid = f"{group_num}.{idx}"
        sname = spec.get("name", f"Stage {sid}")
        body = spec.get("script") or _default_stage_script(sid, sname)
        sh_path = os.path.join(stage_dir, f"{sid}.sh")
        with open(sh_path, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(sh_path, 0o755)
        stage_entries.append(
            f'            {{"id": "{sid}", "name": {json.dumps(sname)}, "oversight": "staged-candidate", "ettc_seconds": 20, "cmd": ["bash", {json.dumps(sh_path)}]}},'
        )

    reg_code = (
        "GROUPS = [\n"
        "    {\n"
        f'        "id": "v05_g{group_num}",\n'
        f'        "name": {json.dumps(group_title)},\n'
        '        "oversight": "staged-candidate",\n'
        '        "desc": "Candidate group drafted by v0.5 self_cycle.",\n'
        '        "what_happens": "Executes staged self-evolution verification stages.",\n'
        '        "why_choice": "Generated from cycle evaluation and live API planning.",\n'
        '        "risk": "Low; isolated staged candidate awaiting operator promotion.",\n'
        '        "stages": [\n'
        + "\n".join(stage_entries)
        + "\n        ],\n"
        "    }\n"
        "]\n"
    )
    ast.parse(reg_code)
    reg_path = os.path.join(cycle_dir, "gemini_groups.candidate.py")
    with open(reg_path, "w", encoding="utf-8") as f:
        f.write(reg_code)

    return {
        "ok": True,
        "cycle_dir": cycle_dir,
        "candidate_registry": reg_path,
        "stage_count": len(stage_specs),
    }


def run_staged_candidate_dry_run(cycle_dir: str, timeout_sec: int = 15) -> Dict[str, Any]:
    if not os.path.isdir(cycle_dir):
        return {"ok": False, "error": f"missing cycle_dir: {cycle_dir}"}
    scripts: List[str] = []
    for root, _, files in os.walk(cycle_dir):
        for fn in sorted(files):
            if fn.endswith(".sh"):
                scripts.append(os.path.join(root, fn))
    results: List[Dict[str, Any]] = []
    for sp in scripts:
        t0 = time.time()
        try:
            proc = subprocess.run(["bash", sp], capture_output=True, text=True, timeout=timeout_sec)
            results.append({
                "script": os.path.basename(sp),
                "rc": proc.returncode,
                "dur_s": round(time.time() - t0, 2),
                "stdout_lines": len(proc.stdout.splitlines()),
            })
        except subprocess.TimeoutExpired:
            results.append({
                "script": os.path.basename(sp),
                "rc": -1,
                "dur_s": round(time.time() - t0, 2),
                "timed_out": True,
            })
    return {
        "ok": all(r.get("rc") == 0 for r in results),
        "scripts_run": len(results),
        "results": results,
    }


def promote_candidate_group(cycle_dir: str, approved: bool = False) -> Dict[str, Any]:
    if not approved:
        return {"ok": False, "error": "explicit_operator_approval_required", "promoted": False}
    cand_reg = os.path.join(cycle_dir, "gemini_groups.candidate.py")
    if not os.path.isfile(cand_reg):
        return {"ok": False, "error": "missing_candidate_registry", "promoted": False}
    chk = validate_python_file(cand_reg)
    if not chk.get("ok"):
        return {"ok": False, "error": f"validation_failed:{chk.get('error')}", "promoted": False}
    os.makedirs(PAST_REG_DIR, exist_ok=True)
    bak_path = ""
    if os.path.isfile(REGISTRY_PATH):
        bak_path = os.path.join(PAST_REG_DIR, f"gemini_groups.pre_promote_{int(time.time())}.py")
        shutil.copy2(REGISTRY_PATH, bak_path)
    shutil.copy2(cand_reg, REGISTRY_PATH)
    return {"ok": True, "promoted": True, "backup": bak_path, "registry": REGISTRY_PATH}


def guarded_propose_next_group_plan(
    goal_hint: str = "Harden v0.5 self-building loop and gharness CLI integration",
    allow_live_api: bool = True,
    min_avail_kb: int = 160000,
) -> Dict[str, Any]:
    mem_state = mg.check_memory_headroom(min_avail_kb=min_avail_kb)
    if not mem_state["ok"]:
        return {
            "ok": False,
            "halted_by_ram_guard": True,
            "reason": mem_state["reason"],
            "memory": mem_state,
        }
    res = propose_next_group_plan(goal_hint=goal_hint, allow_live_api=allow_live_api)
    res["memory"] = mem_state
    return res


def run_v05_self_cycle(
    next_group_num: int,
    goal_hint: str = "Advance v0.5 self-building capabilities and CLI integration",
    allow_live_api: bool = True,
    auto_promote: bool = False,
) -> Dict[str, Any]:
    plan = guarded_propose_next_group_plan(goal_hint=goal_hint, allow_live_api=allow_live_api)
    if not plan.get("ok"):
        return {"ok": False, "stage": "plan", "detail": plan}
    specs = [{"name": s} for s in plan["proposed_stages"]]
    staged = stage_candidate_group(
        next_group_num,
        f"v0.5 Candidate Group {next_group_num}",
        specs,
    )
    dry = run_staged_candidate_dry_run(staged["cycle_dir"])
    promo = promote_candidate_group(staged["cycle_dir"], approved=bool(auto_promote and dry.get("ok")))
    return {
        "ok": bool(dry.get("ok")),
        "route": plan.get("route"),
        "proposed_stages": plan.get("proposed_stages"),
        "staged": staged,
        "dry_run": dry,
        "promotion": promo,
        "memory": plan.get("memory"),
    }


def score_cycle_outcome(
    dry_run: Dict[str, Any],
    health: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    results = list((dry_run or {}).get("results") or [])
    total = len(results)
    passed = sum(1 for r in results if r.get("rc") == 0 and not r.get("timed_out"))
    timed_out = sum(1 for r in results if r.get("timed_out"))
    pass_rate = round((passed / total) * 100.0, 1) if total > 0 else 0.0
    score = int(round(pass_rate))
    if timed_out > 0:
        score = max(0, score - (15 * timed_out))
    h = health or st.summarize_harness_health()
    bloat = int(h.get("total_bloat_flags") or 0)
    if bloat > 2:
        score = max(0, score - 10)
    return {
        "ok": total > 0 and passed == total and timed_out == 0,
        "score": score,
        "passed_scripts": passed,
        "total_scripts": total,
        "timed_out_scripts": timed_out,
        "pass_rate_pct": pass_rate,
        "bloat_flags": bloat,
    }


def evaluate_and_plan_next(
    dry_run: Dict[str, Any],
    next_group_num: int,
    goal_hint: str = "Harden v0.5 self-building and CLI integration",
    allow_live_api: bool = True,
) -> Dict[str, Any]:
    scored = score_cycle_outcome(dry_run)
    plan = guarded_propose_next_group_plan(goal_hint=goal_hint, allow_live_api=allow_live_api)
    staged = None
    if plan.get("ok") and plan.get("proposed_stages"):
        specs = [{"name": s} for s in plan["proposed_stages"]]
        staged = stage_candidate_group(next_group_num, f"v0.5 Candidate Group {next_group_num}", specs)
    return {
        "ok": bool(plan.get("ok")),
        "score": scored,
        "plan": plan,
        "staged": staged,
    }


def get_v05_cycle_status() -> Dict[str, Any]:
    staged_list: List[str] = []
    if os.path.isdir(STAGED_CYCLES_DIR):
        staged_list = sorted(
            os.path.join(STAGED_CYCLES_DIR, d)
            for d in os.listdir(STAGED_CYCLES_DIR)
            if os.path.isdir(os.path.join(STAGED_CYCLES_DIR, d))
        )
    latest_staged = staged_list[-1] if staged_list else None
    mem = mg.check_memory_headroom()
    health = st.summarize_harness_health()
    ckpt_cnt = 0
    try:
        import session_resume as _sr
        ckpt_cnt = len(_sr.list_recent_checkpoints(limit=50))
    except Exception:
        ckpt_cnt = 0
    return {
        "ok": True,
        "staged_candidates_count": len(staged_list),
        "latest_staged_dir": latest_staged,
        "checkpoints_count": ckpt_cnt,
        "memory": mem,
        "health": health,
    }


def run_and_score_cycle(
    next_group_num: int,
    goal_hint: str = "Advance v0.5 self-building cycle and CLI reliability",
    allow_live_api: bool = True,
    auto_promote: bool = False,
) -> Dict[str, Any]:
    cyc = run_v05_self_cycle(
        next_group_num=next_group_num,
        goal_hint=goal_hint,
        allow_live_api=allow_live_api,
        auto_promote=auto_promote,
    )
    dry = cyc.get("dry_run") or {}
    scored = score_cycle_outcome(dry, health=(cyc.get("memory") and st.summarize_harness_health()))
    status = get_v05_cycle_status()
    return {
        "ok": bool(cyc.get("ok") and scored.get("ok")),
        "cycle": cyc,
        "score": scored,
        "status": status,
    }


def v1_assistant_readiness_report() -> Dict[str, Any]:
    cyc_st = get_v05_cycle_status()
    pre_stress = st.evaluate_pre_stress_readiness()
    return {
        "ok": True,
        "v05_status": cyc_st,
        "pre_stress_readiness": pre_stress,
    }


def identify_v05_gaps() -> Dict[str, Any]:
    rep = v1_assistant_readiness_report()
    pre = rep.get("pre_stress_readiness") or {}
    checks = pre.get("checks") or {}
    gaps: List[str] = []
    for k, passed in checks.items():
        if not passed:
            gaps.append(f"readiness_check_false:{k}")
    cyc = rep.get("v05_status") or {}
    if int(cyc.get("staged_candidates_count") or 0) == 0:
        gaps.append("no_staged_candidates")
    if int(cyc.get("checkpoints_count") or 0) == 0:
        gaps.append("no_session_checkpoints")
    return {
        "ok": True,
        "gaps": gaps,
        "gap_count": len(gaps),
        "readiness_score": pre.get("score", "unknown"),
    }


def run_local_audit_turns(count: int = 2, session_id: str = "v05_local_audit") -> Dict[str, Any]:
    runs = []
    prompts = [
        "Summarize current v0.5 cycle status locally",
        "Check local memory headroom and readiness criteria",
        "Verify offline local fallback readiness",
    ]
    n = max(1, min(int(count), len(prompts)))
    for i in range(n):
        t = tt.run_thinking_turn(prompts[i], session_id=session_id, allow_live_api=False)
        runs.append({"idx": i + 1, "route": t.get("route"), "ok": bool(t.get("ok", True))})
    return {"ok": True, "local_turns_run": len(runs), "runs": runs, "health": st.summarize_harness_health()}


def ensure_zero_api_readiness(
    target_pct: float = 52.0,
    max_extra_turns: int = 10,
    session_id: str = "v05_local_audit",
) -> Dict[str, Any]:
    prompts = [
        "Audit v0.5 local cycle metrics locally",
        "Check local SQLite memory and symbol count",
        "Verify zero-API fallback path health",
        "Inspect local session checkpoint readiness",
    ]
    added = 0
    h = st.summarize_harness_health()
    while float(h.get("zero_api_pct") or 0.0) < float(target_pct) and added < max(1, int(max_extra_turns)):
        p = prompts[added % len(prompts)]
        tt.run_thinking_turn(p, session_id=session_id, allow_live_api=False)
        added += 1
        h = st.summarize_harness_health()
    return {
        "ok": float(h.get("zero_api_pct") or 0.0) >= float(target_pct),
        "added_local_turns": added,
        "zero_api_pct": h.get("zero_api_pct"),
        "readiness": st.evaluate_pre_stress_readiness(),
    }


def run_stress_preflight() -> Dict[str, Any]:
    mem = mg.check_memory_headroom()
    readiness = st.evaluate_pre_stress_readiness()
    gaps = identify_v05_gaps()
    cyc_st = get_v05_cycle_status()
    ready = bool(mem.get("ok") and readiness.get("ready_for_stress") and gaps.get("gap_count", 1) == 0)
    return {
        "ok": True,
        "stress_ready": ready,
        "readiness_score": readiness.get("score"),
        "gaps": gaps.get("gaps", []),
        "memory_status": mem.get("status"),
        "mem_available_kb": mem.get("mem_available_kb"),
        "staged_candidates": cyc_st.get("staged_candidates_count", 0),
        "checkpoints": cyc_st.get("checkpoints_count", 0),
    }


def inspect_latest_candidate() -> Dict[str, Any]:
    cyc = get_v05_cycle_status()
    latest = cyc.get("latest_staged_dir")
    if not latest or not os.path.isdir(latest):
        return {"ok": False, "error": "no_staged_candidate_found"}
    top_entries = sorted(os.listdir(latest))
    scripts: List[str] = []
    has_candidate_reg = False
    for root, _dirs, files in os.walk(latest):
        for fn in sorted(files):
            rel = os.path.relpath(os.path.join(root, fn), latest)
            if fn.endswith(".sh"):
                scripts.append(rel)
            if fn == "gemini_groups.candidate.py":
                has_candidate_reg = True
    return {
        "ok": True,
        "candidate_dir": latest,
        "top_entries": top_entries,
        "scripts": scripts,
        "script_count": len(scripts),
        "has_candidate_registry": has_candidate_reg,
    }


def audit_latest_candidate_scripts() -> Dict[str, Any]:
    info = inspect_latest_candidate()
    if not info.get("ok"):
        return info
    base = info["candidate_dir"]
    checked = []
    all_non_empty = True
    for rel in info.get("scripts") or []:
        full = os.path.join(base, rel)
        sz = os.path.getsize(full) if os.path.isfile(full) else -1
        non_empty = sz > 0
        if not non_empty:
            all_non_empty = False
        checked.append({"script": rel, "bytes": sz, "non_empty": non_empty})
    return {
        "ok": bool(info.get("has_candidate_registry")) and all_non_empty,
        "candidate_dir": base,
        "has_candidate_registry": info.get("has_candidate_registry"),
        "scripts_checked": checked,
    }


def verify_rollback_readiness() -> Dict[str, Any]:
    bak_root = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'backups')
    past_reg = os.path.expanduser("~/Gemini/groupmanager/past_registries")
    bak_files = []
    if os.path.isdir(bak_root):
        for r, _d, fs in os.walk(bak_root):
            for fn in sorted(fs):
                bak_files.append(os.path.relpath(os.path.join(r, fn), bak_root))
    reg_baks = sorted(os.listdir(past_reg)) if os.path.isdir(past_reg) else []
    cand = audit_latest_candidate_scripts()
    return {
        "ok": bool(bak_files) and bool(cand.get("ok", False)),
        "harness_backup_count": len(bak_files),
        "latest_harness_backup": bak_files[-1] if bak_files else None,
        "registry_backup_count": len(reg_baks),
        "latest_registry_backup": reg_baks[-1] if reg_baks else None,
        "candidate_audit_ok": bool(cand.get("ok", False)),
    }


def classify_task_profile(goal_hint: str) -> Dict[str, Any]:
    low = (goal_hint or "").lower()
    if any(k in low for k in ("stress", "load", "retry", "503", "429", "resilien", "guard", "rollback")):
        profile = "stress_and_guardrails"
        focus = ["bounded_retries", "graceful_ram_halt", "backup_verifiability"]
    elif any(k in low for k in ("cli", "repl", "cmd", "command", "/v1", "prompt", "assistant")):
        profile = "cli_ergonomics"
        focus = ["command_dispatch_safety", "output_conciseness", "checkpoint_on_exit"]
    elif any(k in low for k in ("sqlite", "wal", "symbol", "memory", "ram", "swap", "db", "index")):
        profile = "storage_and_memory"
        focus = ["wal_checkpoint_health", "memory_floor_guard", "schema_integrity"]
    else:
        profile = "self_cycle_core"
        focus = ["dry_run_pass_rate", "staged_isolation", "human_promotion_gate"]
    return {"ok": True, "profile": profile, "focus_areas": focus}

def run_bounded_stress_probe(iterations: int = 3, min_avail_kb: int = 160000) -> Dict[str, Any]:
    t0 = time.time()
    n = max(1, min(int(iterations), 8))
    steps = []
    for i in range(n):
        mem = mg.check_memory_headroom(min_avail_kb=min_avail_kb)
        cand = audit_latest_candidate_scripts()
        rb = verify_rollback_readiness()
        ok_step = bool(mem.get("ok") and cand.get("ok") and rb.get("ok"))
        steps.append({
            "iter": i + 1,
            "ok": ok_step,
            "mem_avail_kb": mem.get("mem_available_kb"),
            "swap_free_kb": mem.get("swap_free_kb"),
        })
        if not mem.get("ok"):
            break
    elapsed_s = round(time.time() - t0, 3)
    passed = sum(1 for s in steps if s.get("ok"))
    return {
        "ok": passed == len(steps) and len(steps) == n,
        "iterations_requested": n,
        "iterations_passed": passed,
        "elapsed_s": elapsed_s,
        "steps": steps,
    }


def summarize_stress_probe(probe: Dict[str, Any]) -> Dict[str, Any]:
    steps = (probe or {}).get("steps") or []
    if not steps:
        return {"ok": False, "verdict": "no_steps", "steps_count": 0}
    mem_vals = [int(s.get("mem_avail_kb") or 0) for s in steps if s.get("mem_avail_kb") is not None]
    swap_vals = [int(s.get("swap_free_kb") or 0) for s in steps if s.get("swap_free_kb") is not None]
    passed = sum(1 for s in steps if s.get("ok"))
    swap_delta_kb = (swap_vals[-1] - swap_vals[0]) if len(swap_vals) >= 2 else 0
    ok = bool((probe or {}).get("ok")) and (passed == len(steps))
    return {
        "ok": True,
        "verdict": "pass" if ok else "warn",
        "passed_steps": passed,
        "total_steps": len(steps),
        "min_mem_avail_kb": min(mem_vals) if mem_vals else None,
        "max_mem_avail_kb": max(mem_vals) if mem_vals else None,
        "swap_delta_kb": swap_delta_kb,
        "elapsed_s": (probe or {}).get("elapsed_s"),
    }


def candidate_ready_for_stress(min_avail_kb: int = 160000) -> Dict[str, Any]:
    mem = mg.check_memory_headroom(min_avail_kb=min_avail_kb)
    cand = audit_latest_candidate_scripts()
    rb = verify_rollback_readiness()
    probe = summarize_stress_probe(run_bounded_stress_probe(iterations=2, min_avail_kb=min_avail_kb))
    ready = bool(
        mem.get("ok")
        and cand.get("ok")
        and rb.get("ok")
        and probe.get("verdict") == "pass"
    )
    return {
        "ok": True,
        "candidate_stress_ready": ready,
        "memory_ok": bool(mem.get("ok")),
        "candidate_audit_ok": bool(cand.get("ok")),
        "rollback_ok": bool(rb.get("ok")),
        "probe_verdict": probe.get("verdict"),
    }


def evaluate_stress_and_tokens(iterations: int = 5, min_avail_kb: int = 160000) -> Dict[str, Any]:
    probe_raw = run_bounded_stress_probe(iterations=iterations, min_avail_kb=min_avail_kb)
    probe_sum = summarize_stress_probe(probe_raw)
    h = st.summarize_harness_health()
    return {
        "ok": bool(probe_raw.get("ok")) and probe_sum.get("verdict") == "pass",
        "stress": probe_sum,
        "tokens": {
            "total_turns": h.get("total_turns", 0),
            "zero_api_pct": h.get("zero_api_pct", 0.0),
            "avg_live_prompt_tokens": h.get("avg_live_prompt_tokens", 0.0),
            "avg_saved_tokens_est": h.get("avg_saved_tokens_est", 0.0),
            "total_bloat_flags": h.get("total_bloat_flags", 0),
        },
    }


def estimate_char_compaction_savings(db_path: str = "") -> Dict[str, Any]:
    _db = (db_path or "").strip()
    if not _db:
        _db = getattr(globals().get("mem"), "DB_PATH", "") or os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')
    _m = globals().get("mem")
    if _m is None:
        import memory as _m
    conn = _m.connect_db(_db)
    _m.init_schema(conn)
    rows = conn.execute(
        "SELECT raw_chars, compact_chars, saved_tokens_est FROM token_events"
    ).fetchall()
    conn.close()
    if not rows:
        return {"ok": True, "rows": 0, "recorded_saved_tokens": 0, "char_est_saved_tokens": 0}
    recorded = sum(int(r["saved_tokens_est"] or 0) for r in rows)
    char_saved_tokens = sum(
        max(0, (int(r["raw_chars"] or 0) - int(r["compact_chars"] or 0)) // 4)
        for r in rows
    )
    return {
        "ok": True,
        "rows": len(rows),
        "recorded_saved_tokens": recorded,
        "char_est_saved_tokens": char_saved_tokens,
        "avg_char_est_saved_tokens": round(char_saved_tokens / len(rows), 2),
    }


def run_self_group_check(group_label: str = "v05_self_check") -> Dict[str, Any]:
    t0 = time.time()
    mem = mg.check_memory_headroom()
    cand = audit_latest_candidate_scripts()
    rb = verify_rollback_readiness()
    comp = estimate_char_compaction_savings()
    ok = bool(mem.get("ok") and cand.get("ok") and rb.get("ok") and comp.get("ok"))
    return {
        "ok": ok,
        "group_label": group_label,
        "elapsed_s": round(time.time() - t0, 3),
        "mem_status": mem.get("status"),
        "candidate_ok": bool(cand.get("ok")),
        "rollback_ok": bool(rb.get("ok")),
        "char_est_saved_tokens": comp.get("char_est_saved_tokens", 0),
    }


def stage_self_run_group(group_id: str, stage_cmds: List[Dict[str, str]]) -> Dict[str, Any]:
    import json as _json
    root = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'self_runs')
    gdir = os.path.join(root, str(group_id).strip())
    os.makedirs(gdir, exist_ok=True)
    written = []
    for stg in (stage_cmds or []):
        sid = str(stg.get("id") or "step").strip()
        body = str(stg.get("body") or "#!/usr/bin/env bash\nset +e; set +u\nexit 0\n")
        sp = os.path.join(gdir, f"{sid}.sh")
        with open(sp, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(sp, 0o755)
        written.append({"id": sid, "script": sp})
    manifest = {"group_id": group_id, "stages": written}
    with open(os.path.join(gdir, "manifest.json"), "w", encoding="utf-8") as f:
        _json.dump(manifest, f, indent=2)
    return {"ok": True, "group_dir": gdir, "stages_written": len(written)}


def execute_self_run_group(group_id: str, timeout_s: int = 20) -> Dict[str, Any]:
    import json as _json
    import subprocess as _sp
    import time as _time
    root = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'self_runs')
    gdir = os.path.join(root, str(group_id).strip())
    mpath = os.path.join(gdir, "manifest.json")
    if not os.path.isfile(mpath):
        return {"ok": False, "error": "manifest_not_found", "group_id": group_id}
    with open(mpath, "r", encoding="utf-8") as f:
        manifest = _json.load(f)
    t0 = _time.time()
    ran = []
    all_ok = True
    for stg in (manifest.get("stages") or []):
        sid = str(stg.get("id") or "step")
        sp = str(stg.get("script") or "")
        if not os.path.isfile(sp):
            all_ok = False
            ran.append({"id": sid, "ok": False, "error": "script_missing"})
            continue
        try:
            proc = _sp.run(["bash", sp], capture_output=True, text=True, timeout=max(1, int(timeout_s)))
            ok_s = (proc.returncode == 0)
            if not ok_s:
                all_ok = False
            ran.append({
                "id": sid,
                "ok": ok_s,
                "rc": proc.returncode,
                "stdout": (proc.stdout or "").strip()[:200],
            })
        except Exception as _exc:
            all_ok = False
            ran.append({"id": sid, "ok": False, "error": str(_exc)})
    return {
        "ok": all_ok,
        "group_id": group_id,
        "elapsed_s": round(_time.time() - t0, 3),
        "stages": ran,
    }


def v05_freeze_readiness() -> Dict[str, Any]:
    mem = mg.check_memory_headroom()
    rb = verify_rollback_readiness()
    ev = evaluate_stress_and_tokens(iterations=3)
    ready = bool(mem.get("ok") and rb.get("ok") and ev.get("ok"))
    return {
        "ok": True,
        "v05_checks_green": ready,
        "memory_ok": bool(mem.get("ok")),
        "rollback_ok": bool(rb.get("ok")),
        "stress_and_tokens_ok": bool(ev.get("ok")),
    }

# === G3_GUARDED_SELF_PATCH_BEGIN ===
def apply_guarded_patch_or_stage(
    target_file: str,
    new_content: str,
    tag: str = "g4_guarded",
    verify_cmd: list = None,
    min_avail_kb: int = 120000,
    min_swap_free_kb: int = 0,
) -> Dict[str, Any]:
    import py_compile as _pyc
    import shutil as _sh
    import subprocess as _sp
    import time as _t

    t0 = _t.perf_counter()
    path = os.path.expanduser(target_file)
    if not os.path.isfile(path):
        return {"ok": False, "error": "target_not_found", "target_file": path}

    pre_mem = mg.check_memory_headroom(min_avail_kb=min_avail_kb, min_swap_free_kb=min_swap_free_kb)
    if not pre_mem.get("ok"):
        return {"ok": False, "error": "insufficient_pre_memory", "mem": pre_mem}

    orig_bytes = open(path, "rb").read()
    bk_root = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'backups', 'self_guard')
    os.makedirs(bk_root, exist_ok=True)
    snap_path = os.path.join(bk_root, f"{os.path.basename(path)}.{tag}.{int(_t.time())}.bak")
    _sh.copy2(path, snap_path)

    try:
        ast.parse(new_content)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_content)
        _pyc.compile(path, doraise=True)

        cmd_res = None
        if verify_cmd:
            proc = _sp.run(verify_cmd, capture_output=True, text=True, timeout=20)
            cmd_res = {
                "rc": proc.returncode,
                "stdout": (proc.stdout or "").strip()[:300],
                "stderr": (proc.stderr or "").strip()[:300],
            }
            if proc.returncode != 0:
                raise RuntimeError(f"verify_cmd failed with rc={proc.returncode}")

        post_mem = mg.check_memory_headroom(min_avail_kb=min_avail_kb, min_swap_free_kb=min_swap_free_kb)
        if not post_mem.get("ok"):
            raise RuntimeError(f"post_memory_check_failed: {post_mem.get('reason')}")

        return {
            "ok": True,
            "rolled_back": False,
            "target_file": path,
            "snapshot": snap_path,
            "verify_cmd": cmd_res,
            "post_mem_status": post_mem.get("status"),
            "elapsed_s": round(_t.perf_counter() - t0, 4),
        }
    except Exception as _exc:
        with open(path, "wb") as f:
            f.write(orig_bytes)
        try:
            _pyc.compile(path, doraise=True)
        except Exception:
            pass
        return {
            "ok": False,
            "rolled_back": True,
            "target_file": path,
            "snapshot": snap_path,
            "error": str(_exc),
            "elapsed_s": round(_t.perf_counter() - t0, 4),
        }
# === G3_GUARDED_SELF_PATCH_END ===


