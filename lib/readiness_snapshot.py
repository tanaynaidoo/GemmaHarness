import json
import os
import sys
import sqlite3

LIB_DIR = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import cycle_report_project as g25
import probe_helpers as g30


def render_confident_snapshot(state_dict: dict, debug: bool = False) -> str:
    import plain_language_renderer as plr
    base = plr.render_state_plain_language(state_dict, debug=debug)
    findings = g30.load_report_findings()
    ci_status, _ = g30.run_ci_probe()
    pstate = g25._load_json(g25.PROJ_FILE, {})
    active_proj = str(pstate.get("active_project") or "none")
    active_path = str(pstate.get("active_path") or "none")
    rep = g25.generate_cycle_report()
    extra = [
        f"Active project: {active_proj} ({active_path})",
        f"CI gate status: {ci_status}",
        f"Cycle report id: {rep.get('cycle_id')} | Next run: {rep.get('suggested_next_run')}",
        "Recorded stage findings: " + ("; ".join(findings) if findings else "none"),
    ]
    return base + "\n" + "\n".join(extra)


def list_projects():
    root = g25.PROJ_ROOT
    if not os.path.isdir(root):
        return []
    return sorted(
        d for d in os.listdir(root)
        if os.path.isdir(os.path.join(root, d))
    )


def build_unified_group_state(base_state: dict) -> dict:
    st = dict(base_state or {})
    findings = g30.load_report_findings()
    ci_status, _ = g30.run_ci_probe()
    rep = g25.generate_cycle_report()
    st['ci_gate_status'] = ci_status
    obs = list(st.get('stageshowedus') or [])
    for item in findings:
        if item and item not in obs:
            obs.append(item)
    st['stageshowedus'] = obs
    if not st.get('proposedaction') and rep.get('suggested_next_run'):
        st['proposedaction'] = str(rep['suggested_next_run'])
    return st


def stage_next_v05_group(group_num: int, goal_hint: str, stage_names=None):
    import self_cycle as sc
    names = [s.strip() for s in (stage_names or []) if isinstance(s, str) and s.strip()]
    if not names:
        plan = sc.propose_next_group_plan(goal_hint=goal_hint, allow_live_api=False)
        names = list(plan.get('proposed_stages') or [])
    specs = [{'name': s} for s in names]
    staged = sc.stage_candidate_group(int(group_num), f'v0.5 Candidate Group {int(group_num)} · {goal_hint[:48]}', specs)
    dry = sc.run_staged_candidate_dry_run(staged['cycle_dir'])
    return {'ok': bool(staged.get('ok') and dry.get('ok')), 'staged': staged, 'dry_run': dry, 'stages': names}


def evaluate_failure_and_recovery(last_run: dict, goal: str = 'g5_recovery_check', active_project: str = '') -> dict:
    failed = int((last_run or {}).get('failed', 0))
    passed = int((last_run or {}).get('passed', 0))
    total = int((last_run or {}).get('total', passed + failed))
    suggestion = g25.suggest_next_run(
        {'goal': goal},
        {'failed': failed, 'passed': passed, 'total': total},
        {'goal': goal},
        {'active_project': active_project},
    )
    return {
        'ok': True,
        'has_failures': failed > 0,
        'passed': passed,
        'failed': failed,
        'total': total,
        'suggested_next_run': suggestion,
    }


def collect_v05_diagnostics(group_id: str, group_name: str, passed_stages=None, failed_stages=None) -> dict:
    import harness_state_vars as hsv
    db_info = g30.audit_db_impasses()
    mem = g30.read_memory_breakdown()
    st = hsv.HarnessStateVars(
        group_id=str(group_id),
        group_name=str(group_name),
        api_state='offline_first_no_429',
        mode_state='offline',
        memory_headroom_kb=int(mem.get('MemAvailable_KB', 0)),
        db_health={
            'ok': bool(db_info.get('ok', False)),
            'open_impasses': int(db_info.get('open_impasses', 0)),
            'rules_count': int(db_info.get('rules_count', 0)),
        },
        debug_enabled=True,
    ).to_dict()
    st['passed_stages'] = list(passed_stages or [])
    st['failed_stages'] = list(failed_stages or [])
    return build_unified_group_state(st)


def summarize_batch_evaluation(block_text: str) -> dict:
    import harness_group_ui as hgui
    res = hgui.evaluate_prompt_block_local(block_text or '')
    rows = list((res or {}).get('results') or [])
    serialized = ' | '.join(str(r) for r in rows)
    has_math_err = 'MATH-ERR' in serialized
    has_unknown = 'HONEST-UNKNOWN' in serialized
    return {
        'ok': bool((res or {}).get('ok', False)),
        'count': int((res or {}).get('count', len(rows))),
        'api_tokens_used': int((res or {}).get('api_tokens_used', 0)),
        'has_math_err': has_math_err,
        'has_honest_unknown': has_unknown,
        'summary_text': serialized[:240],
    }


# === GEMMAHARNESS_V05_EMPIRICAL_METRICS ===
def _resolve_gemmaharness_db(db_path=None):
    if db_path and os.path.isfile(db_path):
        return db_path
    try:
        import probe_helpers as g30
        cand = getattr(g30, "DB_FILE", None)
        if cand and os.path.isfile(cand):
            return cand
    except Exception:
        pass
    for rel in (
        "data/harness.db",
        "harness.db",
        "group_cycle/harness.db",
    ):
        fp = os.path.join(os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), rel)
        if os.path.isfile(fp):
            return fp
    return db_path or os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'harness.db')


def collect_gemmaharness_metrics(db_path=None):
    import sqlite3, time
    t0 = time.perf_counter()
    p = _resolve_gemmaharness_db(db_path)
    quota_429 = 0
    local_open = 0
    total_open = 0
    rules_count = 0
    integrity = "missing"
    if p and os.path.isfile(p):
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
        try:
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            open_rows = con.execute("SELECT reason FROM g14_impasses WHERE resolved = 0").fetchall()
            total_open = len(open_rows)
            for (reason,) in open_rows:
                txt = (reason or "")
                if "429" in txt or "quota" in txt.lower():
                    quota_429 += 1
                else:
                    local_open += 1
            rules_count = con.execute("SELECT COUNT(*) FROM g3_dynamic_rules").fetchone()[0]
        finally:
            con.close()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "runner": "GemmaHarness",
        "version": "0.5-offline-lite",
        "db_path": p,
        "api_tokens_used": 0,
        "sqlite_integrity": integrity,
        "total_open_impasses": total_open,
        "quota_429_impasses": quota_429,
        "local_open_impasses": local_open,
        "rules_count": rules_count,
        "query_latency_ms": elapsed_ms,
    }


# === GH5_CLASSIFIED_METRICS ===
def gh5_classified_metrics() -> dict:
    base = collect_gemmaharness_metrics() if 'collect_gemmaharness_metrics' in globals() else {}
    c429 = int(base.get('quota_429_impasses', 0) or 0)
    c503 = 0
    tloc = 0
    try:
        db_p = base.get('db_path') or os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')
        con = sqlite3.connect(f'file:{db_p}?mode=ro', uri=True, timeout=5)
        rows = con.execute('SELECT reason FROM g14_impasses WHERE resolved = 0').fetchall()
        con.close()
        c429 = sum(1 for (r,) in rows if '429' in (r or '') or 'quota' in (r or '').lower())
        c503 = sum(1 for (r,) in rows if '503' in (r or ''))
        tloc = sum(1 for (r,) in rows if '429' not in (r or '') and 'quota' not in (r or '').lower() and '503' not in (r or ''))
    except Exception:
        pass
    out = dict(base)
    out['cloud_quota_429_impasses'] = c429
    out['cloud_transient_503_impasses'] = c503
    out['true_local_open_impasses'] = tloc
    return out
# === END_GH5_CLASSIFIED_METRICS ===
