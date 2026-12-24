"""Phase 3 Structured Cycle Batch UI: interactive approval gates & reporting."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import time
from pathlib import Path
from typing import Any

import batch_impasse as _imp
import batch_render as _rnd
import batch_presets as _pre
import batch_stages as _stg

APPROVE_WORDS = {"1", "y", "yes", "approve", "ok", "go", "run"}
CANCEL_WORDS = {"cancel", "stop", "abort", "quit", "exit", "q"}


def _detect_debug(explicit: bool = False) -> bool:
    if explicit or os.environ.get("GH_DEBUG") == "1":
        return True
    try:
        import g36_config as _cfg
        return bool(_cfg.load_settings().get("debug_mode"))
    except Exception:
        return False


def _overall(completed: list[dict[str, Any]], cancelled: bool = False) -> str:
    if any(g.get("verdict") == "BLOCKED" for g in completed):
        return "BLOCKED"
    if any(g.get("verdict") == "FAIL" for g in completed):
        return "FAIL"
    return "CANCELLED" if cancelled else "PASS"


def _finalize(root: Path, state: dict[str, Any], verdict: str, note: str = "") -> str:
    comp = list(state.get("completed") or [])
    tot = len(state.get("groups") or [])
    fr = _rnd.render_final_report(comp, total_groups=tot, verdict=verdict, note=note)
    try:
        rdir = root / "state" / "reports"
        rdir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        payload = {"schema": "cycle_v1_batch_report", "version": _imp.CYCLE_V1_VERSION, "run_id": f"cb_{ts}",
                   "confidence": round(float(state.get("confidence", 1.0)), 2), "verdict": verdict,
                   "total_groups": tot, "completed_groups": len(comp), "note": note, "impasse": state.get("impasse"),
                   "groups": [{k: v for k, v in g.items() if k != "rendered_cards"} for g in comp]}
        (rdir / "latest_cycle_batch.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        (rdir / "latest_cycle_batch.md").write_text(fr, encoding="utf-8")
        bdir = rdir / "batches"; bdir.mkdir(parents=True, exist_ok=True)
        (bdir / f"cb_{ts}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        (bdir / f"cb_{ts}.md").write_text(fr, encoding="utf-8")
    except Exception:
        pass
    return fr


def _step_execute(root: Path, state: dict[str, Any], user_ack: str) -> tuple[str, dict[str, Any] | None]:
    groups, total = state["groups"], len(state["groups"])
    debug, auto, cont = bool(state.get("debug")), bool(state.get("auto_approve")), bool(state.get("continue_on_fail"))
    chunks: list[str] = []
    while state["idx"] < total:
        t0 = time.monotonic()
        gr = _stg.run_group(root, groups[state["idx"]])
        state["completed"].append(gr)
        state["idx"] += 1
        nxt = groups[state["idx"]] if state["idx"] < total else None
        chunks.append(_rnd.render_thinking(
            [f"Executed Group {gr['index']}/{total}: {gr['title']}", f"Verdict: {gr['verdict']} ({gr['passed']}/{gr['total']})"],
            f"render report for {gr['id']}", time.monotonic() - t0))
        chunks.append(gr["rendered_cards"])
        chunks.append(_rnd.render_batch_report(gr))
        chunks.append(_rnd.render_post_group_report(gr, nxt, total_groups=total, debug=debug, user_ack=user_ack))
        _pc = float(state.get("confidence", 1.0))
        _nc = _imp.update_confidence(_pc, gr)
        state["confidence"] = _nc
        if gr["verdict"] in ("BLOCKED", "FAIL") and not cont:
            if _imp.should_emit_impasse(_nc, gr):
                _ip = _imp.build_impasse_payload(gr, _nc, prev_confidence=_pc)
                _ir = _imp.render_impasse_report(_ip)
                _imp.save_impasse(root, _ip, _ir)
                state["impasse"] = _ip
                chunks.append(_ir)
            chunks.append(_finalize(root, state, gr["verdict"], note=f"Stopped G{gr['index']} ({gr['verdict']}) conf={_nc:.2f}."))
            return "\n\n".join(chunks), None
        if not nxt:
            chunks.append(_finalize(root, state, _overall(state["completed"]), note="All planned groups finished."))
            return "\n\n".join(chunks), None
        if not auto:
            return "\n\n".join(chunks), {"p3_gate": "batch", "batch_state": state}
        user_ack = "auto_approve"
    chunks.append(_finalize(root, state, _overall(state["completed"])))
    return "\n\n".join(chunks), None


def handle_cycle_batch_command(
    raw: str,
    root: Path | None = None,
    pending_gate: dict[str, Any] | None = None,
    mode: str | None = None,
) -> tuple[str, dict[str, Any] | None]:
    rp = Path(root).resolve() if root else Path.home() / "Gemini" / "harness"
    text = (raw or "").strip()
    if isinstance(pending_gate, dict) and pending_gate.get("p3_gate") == "batch":
        state = dict(pending_gate.get("batch_state") or {})
        groups, idx = state.get("groups") or [], int(state.get("idx", 0))
        low = text.lower()
        if low in APPROVE_WORDS:
            return _step_execute(rp, state, user_ack="1 (approved)")
        if low in CANCEL_WORDS:
            return _finalize(rp, state, _overall(state.get("completed") or [], True), note="Cancelled by user."), None
        if text.startswith("2"):
            rev = text[1:].strip()
            if not rev:
                return "Enter revision after 2 (e.g. '2 read-only', '2 skip suite', or '2 cancel').", {"p3_gate": "batch", "batch_state": state}
            if idx >= len(groups):
                return _finalize(rp, state, _overall(state.get("completed") or [])), None
            if _pre.apply_revision(groups[idx], rev) == "cancel":
                return _finalize(rp, state, _overall(state.get("completed") or [], True), note="Cancelled during revision."), None
            return _rnd.render_plan_card(groups[idx], len(groups)), {"p3_gate": "batch", "batch_state": state}
        return "Awaiting batch confirmation: enter 1 (approve), 2 <changes>, or cancel.", {"p3_gate": "batch", "batch_state": state}

    arg = text
    for pfx in ("/cycle batch", "cycle batch", "$cycle batch"):
        if arg.lower().startswith(pfx):
            arg = arg[len(pfx):].strip()
            break
    t0 = time.monotonic()
    try:
        groups, opts = _pre.build_preset_groups(arg or "audit")
    except Exception as exc:
        return f"BATCH_ERROR: {type(exc).__name__}: {exc}", None
    if str(mode or "").lower() == "readonly":
        for g in groups:
            _pre.apply_revision(g, "read-only")
    state = {"groups": groups, "idx": 0, "completed": [], "auto_approve": bool(opts.get("auto_approve")),
             "debug": _detect_debug(bool(opts.get("debug"))), "continue_on_fail": bool(opts.get("continue_on_fail"))}
    if state["auto_approve"]:
        return _step_execute(rp, state, user_ack="auto_approve")
    head = _rnd.render_thinking(
        [f"Prepared {len(groups)} group(s) for '{(arg or 'audit')[:32]}'", "Safety guards armed (Frozen G1 enforced)"],
        f"await approval for Group 1 ({groups[0]['title']})", time.monotonic() - t0)
    return head + "\n\n" + _rnd.render_plan_card(groups[0], len(groups)), {"p3_gate": "batch", "batch_state": state}


def run_cycle_batch_cli(root: Path, arg: str = "audit") -> int:
    rp = Path(root).resolve()
    try:
        groups, opts = _pre.build_preset_groups(arg or "audit")
    except Exception as exc:
        print(f"BATCH_ERROR: {type(exc).__name__}: {exc}")
        return 1
    state = {"groups": groups, "idx": 0, "completed": [], "auto_approve": True,
             "debug": _detect_debug(bool(opts.get("debug"))), "continue_on_fail": bool(opts.get("continue_on_fail"))}
    out, _ = _step_execute(rp, state, user_ack="cli_auto")
    print(out)
    return 0 if _overall(state["completed"]) == "PASS" else 1
