"""Phase 3 REPL /cycle extensions: reflect, plan, spec, chain, suite, report, doctor."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import cycle_planner as _cpl
import cycle_spec as _cs
import multi_cycle_driver as _mcd
import reflection_store as _rfs


def _repo(root: str | Path | None) -> Path:
    return Path(root).expanduser().resolve() if root else Path("~/Gemini/harness").expanduser().resolve()


def _format_report(rp: Path) -> str:
    lines = ["=== P3_REPL_REPORT ==="]
    mc_path = rp / "state" / "reports" / "latest_multi_cycle.json"
    if mc_path.is_file():
        try:
            mc = json.loads(mc_path.read_text(encoding="utf-8"))
            lines.append(
                f"multi_cycle: verdict={mc.get('overall_verdict')} cycles={mc.get('cycles_run')}/{mc.get('max_cycles')} "
                f"stop={mc.get('stop_reason')} goal={str(mc.get('goal', ''))[:60]}"
            )
            if mc.get("needs_human_input"):
                lines.append("needs_human: " + "; ".join(str(x) for x in mc["needs_human_input"][:3]))
        except Exception as exc:
            lines.append(f"multi_cycle: unreadable ({exc})")
    pkt = _rfs.build_reflection_packet(rp, query="")
    sq, sm = pkt["sqlite"], pkt["self_model"]
    lines.append(
        f"mode={pkt['mode']} mods={sm['module_count']} orphans={sm['orphan_count']} "
        f"impasses={len(sq['open_impasses'])} latest_verdict={pkt['latest_report'].get('verdict')}"
    )
    return "\n".join(lines)


def dispatch_repl_cycle(
    raw: str,
    root: str | Path | None = None,
    pending_gate: dict[str, Any] | None = None,
    mode: Any = None,
) -> tuple[str, dict[str, Any] | None] | None:
    # [B19] Structured Cycle Batch UI
    _b19_raw = (raw or '').strip()
    _b19_low = _b19_raw.lower()
    if (isinstance(pending_gate, dict) and pending_gate.get('p3_gate') == 'batch') or _b19_low.startswith(('/cycle batch', 'cycle batch', '$cycle batch')):
        import cycle_batch_ui as _b19_ui
        return _b19_ui.handle_cycle_batch_command(_b19_raw, root=root, pending_gate=pending_gate, mode=mode)
    """Handle Phase 3 /cycle subcommands; return None when caller should handle legacy subcommands."""
    rp = _repo(root)
    txt = (raw or "").strip()

    if pending_gate and pending_gate.get("p3_gate"):
        if txt in ("1", "y", "yes", "apply"):
            act = pending_gate["p3_gate"]
            goal = str(pending_gate.get("goal") or "")
            if act == "chain":
                res = _mcd.run_multi_cycle(rp, goal, max_cycles=int(pending_gate.get("budget", 6)), apply=True)
                return (
                    f"[/cycle chain] verdict={res['overall_verdict']} cycles={res['cycles_run']} stop={res['stop_reason']}",
                    None,
                )
            if act == "spec":
                res = _cs.execute_cycle_spec(rp, pending_gate["spec"], sandbox_first=True, apply=True)
                return (
                    f"[/cycle spec] verdict={res['overall_verdict']} sandbox={res['sandbox_ok']} rb={res['rolled_back']}",
                    None,
                )
        if txt in ("2", "n", "no", "cancel"):
            return ("[/cycle] Cancelled Phase 3 pending apply.", None)
        return None

    if not txt.lower().startswith("/cycle"):
        return None
    parts = txt.split(None, 2)
    if len(parts) < 2:
        return None
    sub = parts[1].lower()
    arg = parts[2].strip() if len(parts) > 2 else ""

    if sub == "reflect":
        pkt = _rfs.build_reflection_packet(rp, query=arg)
        sq, sm = pkt["sqlite"], pkt["self_model"]
        msg = (
            f"[/cycle reflect] mode={pkt['mode']} mods={sm['module_count']} orphans={sm['orphan_count']} "
            f"impasses={len(sq['open_impasses'])} sb_runs={len(sq['recent_sandbox'])} "
            f"rep={pkt['latest_report'].get('verdict')}"
        )
        return (msg, None)

    if sub == "plan":
        apply_req = "--apply" in arg
        goal = arg.replace("--apply", "").strip() or "scan repo"
        plan = _cpl.plan_coding_goal(rp, goal, apply=apply_req)
        qs = ("\nQuestions: " + "; ".join(plan["clarification_questions"])) if plan["clarification_questions"] else ""
        msg = (
            f"[/cycle plan] status={plan['status']} intent={plan['intent']['intent']} "
            f"steps={len(plan['cycle_spec']['steps'])} apply={plan['apply_requested']}{qs}"
        )
        return (msg, None)

    if sub == "suite":
        r = subprocess.run(["python3", str(rp / "tests" / "run_suite.py")], capture_output=True, text=True, timeout=15)
        out = (r.stdout or r.stderr).strip()
        return (f"[/cycle suite] rc={r.returncode} {out}", None)

    if sub in ("p3report", "report-p3"):
        return (_format_report(rp), None)

    if sub == "doctor":
        import health_audit as _ha
        rep = _ha.run_health_audit(rp, run_suite=False)
        bad = [k for k, v in rep["gates"].items() if not v]
        return (f"[/cycle doctor] ready={rep['green_light_ready']} failed={bad}", None)

    if sub == "chain":
        apply_req = "--apply" in arg
        goal = arg.replace("--apply", "").strip() or "verify repo"
        if not apply_req:
            gate = {"p3_gate": "chain", "goal": goal, "budget": 6}
            pre = _mcd.run_multi_cycle(rp, goal, max_cycles=3, apply=False)
            return (
                f"[/cycle chain dry-run] verdict={pre['overall_verdict']} cycles={pre['cycles_run']} "
                f"stop={pre['stop_reason']} | Reply 1 to apply or 2 to cancel.",
                gate,
            )
        res = _mcd.run_multi_cycle(rp, goal, max_cycles=6, apply=True)
        return (
            f"[/cycle chain] verdict={res['overall_verdict']} cycles={res['cycles_run']} stop={res['stop_reason']}",
            None,
        )

    if sub == "spec":
        if not arg:
            return ("[/cycle spec] Usage: /cycle spec <json_or_relpath> [--apply]", None)
        apply_req = "--apply" in arg
        raw_sp = arg.replace("--apply", "").strip()
        try:
            sp = json.loads(raw_sp) if raw_sp.startswith("{") else json.loads((rp / raw_sp).read_text(encoding="utf-8"))
        except Exception as exc:
            return (f"[/cycle spec] ERROR invalid spec JSON/path: {exc}", None)
        if not apply_req:
            res = _cs.execute_cycle_spec(rp, sp, sandbox_first=True, apply=False)
            gate = {"p3_gate": "spec", "spec": sp, "goal": sp.get("goal", "")}
            return (
                f"[/cycle spec dry-run] verdict={res['overall_verdict']} sb={res['sandbox_ok']} | Reply 1 to apply or 2 to cancel.",
                gate,
            )
        res = _cs.execute_cycle_spec(rp, sp, sandbox_first=True, apply=True)
        return (f"[/cycle spec] verdict={res['overall_verdict']} sb={res['sandbox_ok']} rb={res['rolled_back']}", None)

    return None
