"""Phase 3 Batch UI Renderer: rounded Unicode box cards & honest reports."""
from __future__ import annotations

from typing import Any

W = 54
DIV = "=" * 46
DASH = "-" * 44


def _clip(text: str, width: int) -> str:
    s = str(text).replace("\r", " ").replace("\n", " ").strip()
    return s if len(s) <= width else s[: max(0, width - 1)] + "\u2026"


def _bl(text: str, width: int = W) -> str:
    return f"\u2502 {_clip(text, width - 4).ljust(width - 4)} \u2502"


def _bt(w: int = W) -> str:
    return "\u256d" + ("\u2500" * (w - 2)) + "\u256e"


def _bm(w: int = W) -> str:
    return "\u251c" + ("\u2500" * (w - 2)) + "\u2524"


def _bb(w: int = W) -> str:
    return "\u2570" + ("\u2500" * (w - 2)) + "\u256f"


def render_thinking(bullets: list[str], action: str, elapsed_s: float) -> str:
    lines = [f"\u2022 {b}" for b in bullets]
    lines.append(f"Thinking Done. Current Action: {action} ({elapsed_s:.2f}s)")
    return "\n".join(lines)


def render_plan_card(group: dict[str, Any], total_groups: int) -> str:
    gnum = int(group.get("index", 1))
    title = group.get("title", group.get("id", "group"))
    out = [_bt(), _bl(f"GROUP {gnum}/{total_groups} PLAN: {title}"), _bm()]
    for st in group.get("stages") or []:
        mut = "mutating" if st.get("mutating") else "read-only"
        sk = " [SKIP]" if st.get("skipped") else ""
        out.append(_bl(f"\u2022 Stage {st.get('id', '?')} : {st.get('label', st.get('action', 'stage'))} ({mut}){sk}"))
        if st.get("mutating") and not st.get("skipped"):
            _tgt = st.get("target") or ""
            if st.get("action") == "patch_anchor" and _tgt:
                _o = len(str(st.get("old") or "").splitlines())
                _n = len(str(st.get("new") or "").splitlines())
                out.append(_bl(f"    preview: {_tgt} (patch -{_o}/+{_n}L)"))
            elif st.get("action") == "spec" and isinstance(st.get("spec"), dict):
                _ss = list(st["spec"].get("steps") or [])
                _ts = [str(x.get("target") or x.get("action")) for x in _ss[:2]]
                out.append(_bl(f"    preview: {len(_ss)} step(s) -> {', '.join(_ts)}"))
            elif _tgt:
                out.append(_bl(f"    preview: {st.get('action')} -> {_tgt}"))
    note = str(group.get("revision_note") or "").strip()
    if note:
        out.extend([_bm(), _bl(f"Revision: {note}")])
    out.extend([_bm(), _bl("Do you approve? 1 to approve, 2 to make changes"), _bb()])
    return "\n".join(out)


def render_stage_header(group_index: int) -> str:
    return f"\u2550\u2550 GROUP {group_index} \u2550\u2550\n{DIV}"


def render_stage_card(result: dict[str, Any]) -> str:
    status = str(result.get("status", "PASS")).upper()
    rc = int(result.get("rc", 0))
    dur = float(result.get("duration_s", 0.0))
    tag = f"FAIL rc={rc} {dur:.2f}s" if (status == "FAIL" and rc != 0) else f"{status} {dur:.2f}s"
    lines = [f"+-[ {result.get('id', '?')} {result.get('label', 'stage')} ]-[ {tag} ]"]
    body = [ln for ln in str(result.get("output") or "").splitlines() if ln.strip()] or ["(no output)"]
    for ln in body[:8]:
        lines.append(f"| {_clip(ln, 76)}")
    if len(body) > 8:
        lines.append(f"| ... (+{len(body) - 8} more lines)")
    lines.append(f"+{DASH}")
    return "\n".join(lines)


def render_batch_report(group_res: dict[str, Any]) -> str:
    gid = group_res.get("id", "group")
    out = [
        _bt(), _bl(f"GEMMAHARNESS BATCH REPORT ({gid})"), _bm(),
        _bl(f"Duration: {float(group_res.get('duration_s', 0.0)):.2f}s   Passed: {group_res.get('passed', 0)}/{group_res.get('total', 0)}"),
        _bm(),
    ]
    for sr in group_res.get("stages") or []:
        sid = str(sr.get("id", "?")).ljust(4)
        lbl = _clip(str(sr.get("label", "stage")), 19).ljust(19)
        st = str(sr.get("status", "?")).upper().ljust(8)
        sd = f"{float(sr.get('duration_s', 0.0)):.2f}s".rjust(6)
        out.append(_bl(f"{sid} {lbl} {st} {sd}"))
    out.append(_bb())
    return "\n".join(out)


def render_post_group_report(
    group_res: dict[str, Any],
    next_group: dict[str, Any] | None,
    *,
    total_groups: int,
    debug: bool = False,
    user_ack: str = "1 (approved)",
) -> str:
    stages = group_res.get("stages") or []
    failed = [s for s in stages if s.get("status") in ("FAIL", "BLOCKED")]
    skipped = [s for s in stages if s.get("status") == "SKIPPED"]
    showed = f"{group_res.get('passed', 0)}/{group_res.get('total', 0)} passed in {float(group_res.get('duration_s', 0.0)):.2f}s"
    if failed:
        obs = "Issues detected: " + ", ".join(f"{s['id']} {s['label']} ({s['status']})" for s in failed) + "."
        prop = "Halt or revise before proceeding." if any(s["status"] == "BLOCKED" for s in failed) else "Review failures, then choose 1 to continue or 2 to revise."
    elif skipped:
        obs = f"{len(skipped)} stage(s) skipped by revision/policy; remaining checks passed."
        prop = f"Proceed to Group {next_group['index']} ({next_group['title']})." if next_group else "Finalize run report."
    else:
        obs = "All executed stages completed cleanly with zero errors."
        prop = f"Proceed to Group {next_group['index']} ({next_group['title']})." if next_group else "Finalize run report."
    lines = [
        f"Post-Group Report & Next Group {next_group['index'] if next_group else 'Done'}:",
        f"What verification showed: {showed}.",
        f"Comments and observations: {obs}",
        f"Proposed next action: {prop}",
        "Confirmation for next actions: " + ("Awaiting 1 (approve) or 2 (make changes)" if next_group else "All groups finished."),
    ]
    if debug:
        fr = f"{len(failed)}_failed" if failed else "none"
        lines.append(
            f"[DEBUG VARS] $stageshowedus={_clip(showed, 36)} | $groupfailedresponse={fr} | "
            f"$proposedaction={_clip(prop, 36)} | $useracknowledge={_clip(user_ack, 20)}"
        )
    if next_group:
        lines.extend(["", render_plan_card(next_group, total_groups)])
    return "\n".join(lines)


def render_final_report(completed: list[dict[str, Any]], *, total_groups: int, verdict: str, note: str = "") -> str:
    dur = sum(float(g.get("duration_s", 0.0)) for g in completed)
    tp = sum(int(g.get("passed", 0)) for g in completed)
    tt = sum(int(g.get("total", 0)) for g in completed)
    n = len(completed)
    out = [
        _bt(), _bl(f"FINAL RUN REPORT (Cycles 1-{n} Complete)"), _bm(),
        _bl(f"Overall: {verdict}  Groups: {n}/{total_groups}  Passed: {tp}/{tt}  {dur:.2f}s"),
        _bm(),
    ]
    for g in completed:
        gid = _clip(str(g.get("id", "group")), 18).ljust(18)
        gv = str(g.get("verdict", "PASS")).upper().ljust(8)
        gp = f"{g.get('passed', 0)}/{g.get('total', 0)}".ljust(6)
        gd = f"{float(g.get('duration_s', 0.0)):.2f}s".rjust(6)
        out.append(_bl(f"G{g.get('index', '?')} {gid} {gv} {gp} {gd}"))
    if note:
        out.extend([_bm(), _bl(note)])
    out.append(_bb())
    return "\n".join(out)
