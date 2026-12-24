"""Cycle v1 Confidence Tracking & Rich Deterministic Impasse Reports."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import batch_render as _rnd

CYCLE_V1_VERSION = "1.0.0"
IMPASSE_THRESHOLD = 0.50


def classify_failure(stage_res: dict[str, Any]) -> dict[str, Any]:
    st = str(stage_res.get("status", "")).upper()
    out = str(stage_res.get("output") or "")
    low = out.lower()
    if st == "BLOCKED" or "frozen g1" in low:
        return {"kind": "frozen_g1_block", "hints": ["Protected Frozen G1 region.", "Route edit outside G1 markers."],
                "options": ["1) Cancel safely (keep G1 intact)", "2) Revise stage to target non-G1 module", "3) Use $$ emergency tool only if explicitly approved"]}
    if "syntaxerror" in low or "indentationerror" in low:
        return {"kind": "syntax_error", "hints": ["AST parse failed.", "Check line number in evidence."],
                "options": ["1) Run deterministic ast_repair in sandbox", "2) Inspect/edit file manually", "3) Skip stage and continue"]}
    if "anchor count=" in low or "anchor" in low:
        return {"kind": "anchor_mismatch", "hints": ["Anchor matched 0 or >1 times.", "Inspect file before patching."],
                "options": ["1) Revise patch with unique anchor", "2) Inspect target file", "3) Abort batch"]}
    if "timeout" in low:
        return {"kind": "timeout", "hints": ["Stage timed out.", "Split into smaller groups."],
                "options": ["1) Split stage into smaller group", "2) Retry once", "3) Cancel batch"]}
    if "no such file" in low or "missing" in low or "filenotfound" in low:
        return {"kind": "missing_file", "hints": ["Path/module missing.", "Check path from repo root."],
                "options": ["1) Correct target path", "2) Create prerequisite file", "3) Skip stage"]}
    if "no_stray_p2_scripts" in low or "stray_p2" in low:
        return {"kind": "stray_temp_scripts", "hints": ["Stray _p2_*.py scripts in ~/", "Clean before doctor gate."],
                "options": ["1) Remove stray _p2_*.py scripts and re-run", "2) Ignore for in-progress debug run"]}
    if "suite" in str(stage_res.get("action", "")).lower() or "assert" in low:
        return {"kind": "test_failure", "hints": ["Test assertion failed.", "Check change vs test."],
                "options": ["1) Inspect failing test traceback", "2) Roll back or patch regression", "3) Pause at impasse"]}
    return {"kind": "runtime_error", "hints": ["Non-zero exit/exception.", "Review evidence above."],
            "options": ["1) Revise stage arguments", "2) Run diagnostic read-only check", "3) Escalate to $$ emergency session"]}


def update_confidence(current: float, group_res: dict[str, Any], *, repair_failed: bool = False) -> float:
    vd = str(group_res.get("verdict", "PASS")).upper()
    if vd == "BLOCKED":
        return 0.0
    if vd == "PASS":
        return round(min(1.0, current + 0.05), 2)
    n_fail = sum(1 for s in (group_res.get("stages") or []) if s.get("status") in ("FAIL", "BLOCKED"))
    drop = 0.35 * max(1, n_fail) + (0.25 if repair_failed else 0.0)
    return round(max(0.0, current - drop), 2)


def should_emit_impasse(confidence: float, group_res: dict[str, Any]) -> bool:
    vd = str(group_res.get("verdict", "PASS")).upper()
    return vd == "BLOCKED" or (vd == "FAIL" and confidence < IMPASSE_THRESHOLD) or vd == "FAIL"


def build_impasse_payload(
    group_res: dict[str, Any],
    confidence: float,
    *,
    prev_confidence: float,
    tried: list[str] | None = None,
) -> dict[str, Any]:
    failed = [s for s in (group_res.get("stages") or []) if s.get("status") in ("FAIL", "BLOCKED")]
    primary = failed[0] if failed else {"id": "?", "label": "unknown", "status": "FAIL", "output": ""}
    cls = classify_failure(primary)
    evidence = [ln.strip() for ln in str(primary.get("output") or "").splitlines() if ln.strip()][:5] or ["(no output)"]
    return {
        "schema": "cycle_v1_impasse_v1",
        "version": CYCLE_V1_VERSION,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "group_id": group_res.get("id", "group"),
        "group_index": int(group_res.get("index", 1)),
        "failed_stage": f"{primary.get('id', '?')} {primary.get('label', 'stage')}",
        "status": primary.get("status", "FAIL"),
        "issue_class": cls["kind"],
        "confidence_before": round(prev_confidence, 2),
        "confidence_after": round(confidence, 2),
        "threshold": IMPASSE_THRESHOLD,
        "what_was_tried": tried or [f"Executed {s.get('id')} {s.get('label')} -> {s.get('status')} ({float(s.get('duration_s',0)):.2f}s)" for s in (group_res.get("stages") or [])],
        "evidence": evidence,
        "suggested_issues": cls["hints"],
        "proposed_options": cls["options"],
        "question_for_user": f"How should Cycle v1 handle '{cls['kind']}' at stage {primary.get('id', '?')}?",
    }


def render_impasse_report(payload: dict[str, Any]) -> str:
    out = [
        _rnd._bt(),
        _rnd._bl(f"IMPASSE REPORT (v{payload.get('version', CYCLE_V1_VERSION)})"),
        _rnd._bm(),
        _rnd._bl(f"Stage: {payload.get('failed_stage')}   Status: {payload.get('status')}"),
        _rnd._bl(f"Class: {payload.get('issue_class')}   Conf: {payload.get('confidence_before'):.2f}->{payload.get('confidence_after'):.2f} (min {payload.get('threshold'):.2f})"),
        _rnd._bm(),
        _rnd._bl("What Was Tried:"),
    ]
    for t in (payload.get("what_was_tried") or [])[:4]:
        out.append(_rnd._bl(f"  - {t}"))
    out.extend([_rnd._bm(), _rnd._bl("Root Cause Evidence:")])
    for ev in (payload.get("evidence") or [])[:4]:
        out.append(_rnd._bl(f"  | {ev}"))
    out.extend([_rnd._bm(), _rnd._bl("Suggested Issues Detected:")])
    for h in (payload.get("suggested_issues") or [])[:3]:
        out.append(_rnd._bl(f"  * {h}"))
    out.extend([_rnd._bm(), _rnd._bl("Proposed Recovery Plan (Needs Approval):")])
    for op in (payload.get("proposed_options") or [])[:3]:
        out.append(_rnd._bl(f"  {op}"))
    out.extend([_rnd._bm(), _rnd._bl(f"Question: {payload.get('question_for_user')}"), _rnd._bb()])
    return "\n".join(out)


def save_impasse(root: Path, payload: dict[str, Any], text: str) -> None:
    try:
        rdir = root / "state" / "reports"
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "latest_impasse.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        (rdir / "latest_impasse.md").write_text(text, encoding="utf-8")
    except Exception:
        pass
