import json
import os
from typing import Dict, Any


def state_var_registry() -> Dict[str, Dict[str, str]]:
    return {
        "group_id": {"type": "str", "plain": "Active group identifier"},
        "group_name": {"type": "str", "plain": "Human-readable group title"},
        "api_state": {"type": "str", "plain": "API availability or routing state"},
        "mode_state": {"type": "str", "plain": "Current execution mode (offline or api)"},
        "ci_gate_status": {"type": "str", "plain": "Latest CI/CD verification gate outcome"},
        "passed_stages": {"type": "list", "plain": "Stage IDs that passed verification"},
        "failed_stages": {"type": "list", "plain": "Stage IDs that failed verification"},
        "stageshowedus": {"type": "list", "plain": "Key observations recorded across stages"},
        "groupfailedresponse": {"type": "list", "plain": "Structured failure and rollback items"},
        "proposedaction": {"type": "str", "plain": "Next proposed step for review"},
        "proposed_group_plan": {"type": "dict", "plain": "Structured stage-by-stage next group proposal"},
        "useracknowledge": {"type": "str", "plain": "Approval or pending status of proposed action"},
        "offline_batch_summary": {"type": "dict", "plain": "Offline batch item count and API token usage"},
        "db_health": {"type": "dict", "plain": "SQLite impasse and dynamic rule counts"},
        "memory_headroom_kb": {"type": "int", "plain": "Available system memory in kilobytes"},
        "rollback_count": {"type": "int", "plain": "Number of automatic safety rollbacks executed"},
        "debug_enabled": {"type": "bool", "plain": "Whether diagnostic debug lines are appended"},
    }


def translate_state_fields(state: Dict[str, Any]) -> Dict[str, str]:
    reg = state_var_registry()
    translated: Dict[str, str] = {}
    for key, meta in reg.items():
        val = state.get(key)
        if key == "memory_headroom_kb":
            mb = round((int(val or 0)) / 1024.0, 1)
            translated[key] = f"{meta['plain']}: {val or 0} KB (~{mb} MB)"
        elif isinstance(val, list):
            translated[key] = f"{meta['plain']}: {len(val)} item(s)"
        elif isinstance(val, dict):
            translated[key] = f"{meta['plain']}: {val}"
        else:
            translated[key] = f"{meta['plain']}: {val if val is not None else 'unset'}"
    return translated


def validate_state_against_registry(state: Dict[str, Any]) -> Dict[str, Any]:
    reg = state_var_registry()
    type_map = {"str": str, "list": list, "dict": dict, "int": int, "bool": bool}
    missing = [k for k in reg if k not in state and k != "proposed_group_plan"]
    mismatched = []
    for k, meta in reg.items():
        if k in state and state[k] is not None:
            exp = type_map.get(meta["type"])
            if exp and not isinstance(state[k], exp):
                mismatched.append(f"{k}:{type(state[k]).__name__}!={meta['type']}")
    return {
        "ok": (len(missing) == 0 and len(mismatched) == 0),
        "registered_count": len(reg),
        "missing": missing,
        "mismatched": mismatched,
    }


def render_state_plain_language(state: Dict[str, Any], debug: bool = False) -> str:
    gid = state.get("group_id") or "current_group"
    gname = state.get("group_name") or gid
    obs = state.get("stageshowedus") or []
    fails = state.get("groupfailedresponse") or []
    passed = state.get("passed_stages") or []
    failed_s = state.get("failed_stages") or []
    proposal = (state.get("proposedaction") or "").strip()
    plan = state.get("proposed_group_plan") or {}
    ack = state.get("useracknowledge") or "pending"
    api_state = state.get("api_state") or "offline_first"
    mode_state = state.get("mode_state") or "offline"
    ci_status = state.get("ci_gate_status") or "not_run"
    batch = state.get("offline_batch_summary") or {}
    db_health = state.get("db_health") or {}
    mem_kb = state.get("memory_headroom_kb") or 0

    lines = [f"Summary for {gname}:"]
    lines.append(f"Execution & gate: mode={mode_state}, api={api_state}, ci_gate={ci_status}.")
    if passed or failed_s:
        lines.append(f"Stage progress: {len(passed)} passed, {len(failed_s)} failed.")

    if obs:
        lines.append("What stages showed us: " + "; ".join(str(x) for x in obs[-5:]) + ".")
    else:
        lines.append("What stages showed us: no stage findings recorded yet.")

    if db_health:
        imp_open = db_health.get("open_impasses", 0)
        rules_cnt = db_health.get("rules_count", 0)
        lines.append(
            f"Local database status: {imp_open} open impasses and {rules_cnt} saved dynamic rules."
        )

    if fails:
        err_items = []
        for item in fails[-5:]:
            if isinstance(item, dict):
                reason = item.get("plain_reason") or "A step ran into an issue"
                status = "safely rolled back" if item.get("rolled_back") else (
                    "recoverable" if item.get("recoverable", True) else "needs attention"
                )
                err_items.append(f"{reason} ({status})")
            else:
                err_items.append(str(item))
        lines.append("Issues encountered: " + "; ".join(err_items) + ".")
    else:
        lines.append("Issues encountered: none.")

    if batch.get("items"):
        lines.append(
            f"Local batch execution: {batch.get('items')} items processed with "
            f"{batch.get('api_tokens', 0)} API tokens."
        )

    if plan and plan.get("stages"):
        lines.append(f"Proposed next group ({plan.get('id', 'next')} · {plan.get('name', '')}) [status={ack}]:")
        for st in plan["stages"]:
            lines.append(f"  - Stage {st.get('id')}: {st.get('name')} [{st.get('oversight', 'live-verify')}] -> {st.get('action', '')}")
        lines.append("Reply 1 to approve and run, or 2 to request changes.")
    elif proposal:
        lines.append(f"Proposed next action (status={ack}): {proposal}")

    out = "\n".join(lines)
    if debug:
        dbg = (
            f"[DEBUG] group={gid} mode={mode_state} api={api_state} ci={ci_status} ack={ack} "
            f"passed={len(passed)} failed={len(failed_s)} rollbacks={state.get('rollback_count', 0)} "
            f"mem_kb={mem_kb} db_health={db_health} raw_fails={fails}"
        )
        out = out + "\n" + dbg
    return out


def save_state_snapshot(state: Dict[str, Any], path: str = None) -> str:
    target = path or os.path.expanduser("~/Gemini/groupmanager/.last_group_report.json")
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    return target


def load_state_snapshot(path: str = None) -> Dict[str, Any]:
    target = path or os.path.expanduser("~/Gemini/groupmanager/.last_group_report.json")
    if not os.path.isfile(target):
        return {}
    with open(target, encoding="utf-8") as f:
        return json.load(f)


def inspect_snapshot_summary(path: str = None) -> Dict[str, Any]:
    data = load_state_snapshot(path)
    if not data:
        return {"ok": False, "reason": "snapshot missing or empty"}
    return {
        "ok": True,
        "group_id": data.get("group_id", ""),
        "passed_count": len(data.get("passed_stages") or []),
        "failed_count": len(data.get("failed_stages") or []),
        "mem_kb": data.get("memory_headroom_kb", 0),
        "db_health": data.get("db_health") or {},
    }
