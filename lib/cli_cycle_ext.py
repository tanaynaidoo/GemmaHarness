"""Phase 3 CLI cycle extensions: reflect, plan, spec, chain, suite."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

EXTRA_ACTIONS = ("reflect", "plan", "spec", "chain", "suite", "doctor", "batch")


def handle_extra_action(act: str, args: Any, rp: Path, as_json: bool) -> int:
    if str(act or '').strip().lower() == 'batch':
        import cycle_batch_ui as _b22_ui
        _cg = getattr(args, 'cycle_goal', None)
        _b_arg = (' '.join(_cg) if isinstance(_cg, (list, tuple)) else str(_cg or '')).strip() or 'audit'
        return _b22_ui.run_cycle_batch_cli(Path(rp) if rp else Path.home()/'Gemini'/'harness', _b_arg)
    goal = " ".join(getattr(args, "cycle_goal", []) or []).strip()
    apply_f = bool(getattr(args, "apply", False))

    if act == "reflect":
        import reflection_store as _rfs
        pkt = _rfs.build_reflection_packet(rp, query=goal)
        if as_json:
            print(json.dumps(pkt, indent=2))
        else:
            sq, sm = pkt["sqlite"], pkt["self_model"]
            print(
                f"REFLECT mode={pkt['mode']} mods={sm['module_count']} orphans={sm['orphan_count']} "
                f"impasses={len(sq['open_impasses'])} sb={len(sq['recent_sandbox'])} rep={pkt['latest_report'].get('verdict')}"
            )
        return 0

    if act == "plan":
        import cycle_planner as _cpl
        plan = _cpl.plan_coding_goal(rp, goal or "scan repo", apply=apply_f)
        if as_json:
            print(json.dumps(plan, indent=2))
        else:
            qs = (" | Q: " + "; ".join(plan["clarification_questions"])) if plan["clarification_questions"] else ""
            print(f"PLAN status={plan['status']} intent={plan['intent']['intent']} steps={len(plan['cycle_spec']['steps'])} apply={plan['apply_requested']}{qs}")
        return 0 if plan["status"] in ("READY", "NO_OP") else 1

    if act == "spec":
        import cycle_spec as _cs
        if not goal:
            print("Usage: gemini cycle spec <spec.json>")
            return 1
        sp = json.loads(goal) if goal.startswith("{") else json.loads((rp / goal).read_text(encoding="utf-8"))
        res = _cs.execute_cycle_spec(rp, sp, sandbox_first=True, apply=apply_f)
        print(json.dumps(res, indent=2) if as_json else f"SPEC verdict={res.get('overall_verdict')} sb={res.get('sandbox_ok')} rb={res.get('rolled_back')}")
        return 0 if res.get("overall_verdict") == "PASS" else 1

    if act == "chain":
        import multi_cycle_driver as _mcd
        res = _mcd.run_multi_cycle(rp, goal or "verify repo", max_cycles=int(getattr(args, "budget", 6)), apply=apply_f)
        print(json.dumps(res, indent=2) if as_json else f"CHAIN verdict={res['overall_verdict']} cycles={res['cycles_run']} stop={res['stop_reason']}")
        return 0 if res.get("overall_verdict") in ("PASS", "NO_OP") else 1

    if act == "suite":
        r = subprocess.run(["python3", str(rp / "tests" / "run_suite.py")], capture_output=True, text=True, timeout=15)
        print((r.stdout or r.stderr).strip())
        return r.returncode

    if act == "doctor":
        import health_audit as _ha
        rep = _ha.run_health_audit(rp, run_suite=False)
        bad = [k for k, v in rep["gates"].items() if not v]
        print(json.dumps(rep, indent=2) if as_json else f"DOCTOR ready={rep['green_light_ready']} g1={rep['details']['g1_sha12']} failed={bad}")
        return 0 if not any(k in bad for k in ("syntax_zero", "lint_zero", "frozen_g1_intact", "required_modules_present")) else 1

    return 1
