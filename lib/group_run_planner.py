import copy
import re
from typing import Dict, Any, List, Optional


_STAGE_HDR_RE = re.compile(
    r"^\+-\[\s*([0-9]+\.[0-9]+)\s+([^\]]+?)\s*\]-\[\s*(PASS|FAIL)(?:\s*\([^\]]*\))?\s*([0-9.]+s)?\s*\]"
)


# === G5_REAL_LOG_PARSER_BEGIN ===
import re as _g5_re

_G5_HDR_RE = _g5_re.compile(
    r"^\+\-\[\s*([0-9]+\.[0-9]+)\s+([^\]]+?)\s*\]\-\[\s*(PASS|FAIL)(?:\s*\([^\]]*\))?\s*([0-9.]+s)?\s*\]"
)
_G5_BAN_RE = _g5_re.compile(r"^══\s*([0-9]+\.[0-9]+)\s*·\s*(.+?)\s*══$")


def _g5_parse_real_cycle_log(raw_text: str):
    passed = []
    failed = []
    findings = []
    failures = []
    cur_id = None
    cur_name = ""
    cur_status = ""
    cur_lines = []

    def _flush():
        nonlocal cur_id, cur_name, cur_status, cur_lines
        if not cur_id:
            return
        body = "\n".join(cur_lines)
        detail = ""
        for item in cur_lines:
            cleaned = item.lstrip("|").strip()
            if cleaned and not cleaned.startswith(("══", "+---")):
                detail = cleaned[:95]
                break
        is_fail = (cur_status == "FAIL") or any(
            tok in body
            for tok in ("Traceback (", "SyntaxError:", "AttributeError:", "FAIL |", "[FAIL]")
        )
        if is_fail:
            failed.append(cur_id)
            failures.append({
                "stage_id": cur_id,
                "stage_name": cur_name,
                "plain_reason": f"Stage {cur_id} ({cur_name}): {detail or 'failed'}",
                "recoverable": True,
                "rolled_back": "ROLLBACK" in body,
            })
        else:
            passed.append(cur_id)
            findings.append(f"Stage {cur_id} ({cur_name}): {detail or 'passed'}")
        cur_id = None
        cur_name = ""
        cur_status = ""
        cur_lines = []

    for line in (raw_text or "").splitlines():
        s = line.strip()
        mh = _G5_HDR_RE.match(s)
        if mh:
            _flush()
            cur_id = mh.group(1)
            cur_name = mh.group(2).strip()
            cur_status = mh.group(3)
            cur_lines = []
            continue
        mb = _G5_BAN_RE.match(s.lstrip("|").strip())
        if mb and not cur_id:
            _flush()
            cur_id = mb.group(1)
            cur_name = mb.group(2).strip()
            cur_status = "PASS"
            cur_lines = []
            continue
        if s.startswith("+---") and cur_id:
            _flush()
        elif cur_id:
            cur_lines.append(line)
    _flush()
    return passed, failed, findings, failures
# === G5_REAL_LOG_PARSER_END ===


def parse_group_run_output(raw_output: str) -> Dict[str, Any]:
    passed: List[str] = []
    failed: List[str] = []
    findings: List[str] = []
    failures: List[Dict[str, Any]] = []
    cur_id: Optional[str] = None
    cur_name: str = ""
    cur_status: str = ""
    cur_lines: List[str] = []

    def _flush() -> None:
        nonlocal cur_id, cur_name, cur_status, cur_lines
        if not cur_id:
            return
        detail = ""
        for ln in cur_lines:
            s = ln.lstrip("| ").strip()
            if s and not s.startswith("══") and not s.startswith("---"):
                detail = s[:95]
        if cur_status == "PASS":
            passed.append(cur_id)
            findings.append(f"Stage {cur_id} ({cur_name}): {detail or 'verified'}")
        elif cur_status == "FAIL":
            failed.append(cur_id)
            failures.append({
                "stage_id": cur_id,
                "stage_name": cur_name,
                "plain_reason": f"Stage {cur_id} ({cur_name}) failed: {detail or 'non-zero exit'}",
                "recoverable": True,
                "rolled_back": False,
            })
        cur_id = None
        cur_name = ""
        cur_status = ""
        cur_lines = []

    for line in (raw_output or "").splitlines():
        m = _STAGE_HDR_RE.match(line.strip())
        if m:
            _flush()
            cur_id = m.group(1)
            cur_name = m.group(2).strip()
            cur_status = m.group(3)
        elif line.startswith("+---"):
            _flush()
        elif cur_id and line.startswith("|"):
            cur_lines.append(line)
    _flush()

    _g5_txt = raw_output or ""
    if not passed and not failed and ("+-[ " in _g5_txt or "══" in _g5_txt):
        _p5, _f5, _fi5, _fa5 = _g5_parse_real_cycle_log(_g5_txt)
        passed.extend(_p5); failed.extend(_f5); findings.extend(_fi5); failures.extend(_fa5)
    return {
        "passed_stages": passed,
        "failed_stages": failed,
        "stageshowedus": findings,
        "groupfailedresponse": failures,
    }


def propose_next_group_run(
    next_group_num: int,
    parsed_report: Dict[str, Any],
    db_health: Optional[Dict[str, Any]] = None,
    goal_hint: str = "Probe failure modes and verify offline/API invariants",
) -> Dict[str, Any]:
    gid = f"p0_g{next_group_num}"
    prefix = str(next_group_num)
    db = db_health or {}
    open_imp = int(db.get("open_impasses", 0) or 0)
    failed = (parsed_report or {}).get("failed_stages") or []

    stages: List[Dict[str, Any]] = [
        {
            "id": f"{prefix}.1",
            "name": "Inspect Prior Snapshot & DB",
            "oversight": "read-only",
            "action": "Verify prior snapshot continuity, SQLite tables, open impasses, and rule counts",
        }
    ]

    if failed:
        stages.append({
            "id": f"{prefix}.2",
            "name": "Remediate Prior Stage Failures",
            "oversight": "active-sandbox",
            "action": f"Re-verify and patch issues surfaced in prior failed stage(s): {', '.join(failed)}",
        })
    elif open_imp > 0:
        stages.append({
            "id": f"{prefix}.2",
            "name": "Probe & Audit Open Impasses",
            "oversight": "live-verify",
            "action": f"Inspect and probe {open_imp} open impasse(s) in g14_impasses for deterministic resolution",
        })
    else:
        stages.append({
            "id": f"{prefix}.2",
            "name": "Deterministic Rule & KB Probe",
            "oversight": "live-verify",
            "action": "Exercise set rule, run rule, and SQLite KB lookup edge cases",
        })

    stages.extend([
        {
            "id": f"{prefix}.3",
            "name": "Failure-Mode & Malformed Input Probe",
            "oversight": "live-verify",
            "action": "Probe division-by-zero, missing rules, unknown KB terms, and slash passthroughs",
        },
        {
            "id": f"{prefix}.4",
            "name": "Live PTY CLI & Batch Probe",
            "oversight": "live-verify",
            "action": "Run interactive PTY session + 20-item $$ batch with 0 API tokens",
        },
        {
            "id": f"{prefix}.5",
            "name": "AST, Compile & CI Gate",
            "oversight": "read-only",
            "action": "Verify ast.parse + py_compile across all harness files and run ci_v05_gate.sh",
        },
    ])

    return {
        "id": gid,
        "name": f"Phase 0 Group {next_group_num} · {goal_hint}",
        "oversight": "active-sandbox",
        "goal": goal_hint,
        "adaptation_history": [],
        "stages": stages,
    }


def _renumber_stages(plan: Dict[str, Any]) -> Dict[str, Any]:
    gid = plan.get("id", "p0_g0")
    m = re.search(r"(\d+)$", gid)
    prefix = m.group(1) if m else "1"
    for idx, st in enumerate(plan.get("stages") or [], start=1):
        st["id"] = f"{prefix}.{idx}"
    return plan


def adapt_group_proposal(plan: Dict[str, Any], change_request: str) -> Dict[str, Any]:
    updated = copy.deepcopy(plan)
    req = (change_request or "").strip()
    low = req.lower()
    stages = list(updated.get("stages") or [])

    rem_id = re.search(r"(?:remove|drop|delete|skip)\s+(?:stage\s+)?([0-9]+\.[0-9]+)", low)
    if rem_id:
        target = rem_id.group(1)
        stages = [s for s in stages if s.get("id") != target]
    elif low.startswith(("remove ", "drop ", "delete ", "skip ")):
        kw = re.sub(r"^(?:remove|drop|delete|skip)\s+(?:stage\s+)?", "", low).strip()
        if kw:
            stages = [
                s for s in stages
                if kw not in s.get("name", "").lower() and kw not in s.get("action", "").lower()
            ]

    ren = re.search(r"(?:rename\s+(?:group\s+)?to|goal\s*[:=])\s*(.+)$", req, flags=re.I)
    if ren:
        new_goal = ren.group(1).strip()
        updated["goal"] = new_goal
        gid_num = re.search(r"(\d+)$", updated.get("id", ""))
        num_s = gid_num.group(1) if gid_num else "Next"
        updated["name"] = f"Phase 0 Group {num_s} · {new_goal}"

    add_m = re.search(r"(?:add(?:\s+stage)?\s*[:\-]?)\s*(.+)$", req, flags=re.I)
    if add_m:
        desc = add_m.group(1).strip()
        stages.append({
            "id": "0.0",
            "name": desc[:42],
            "oversight": "live-verify",
            "action": desc,
        })
    elif not rem_id and not low.startswith(("remove ", "drop ", "delete ", "skip ")) and not ren and req:
        stages.append({
            "id": "0.0",
            "name": f"Custom Probe: {req[:28]}",
            "oversight": "live-verify",
            "action": req,
        })

    updated["stages"] = stages
    _renumber_stages(updated)
    hist = list(updated.get("adaptation_history") or [])
    hist.append(req)
    updated["adaptation_history"] = hist
    return updated


def format_stage_by_stage_proposal(plan: Dict[str, Any], status: str = "pending") -> str:
    lines = [
        f"Proposed Group Run: {plan.get('name')} ({plan.get('id')}) [status={status}]",
        f"Goal: {plan.get('goal', '')}",
    ]
    if plan.get("adaptation_history"):
        lines.append(
            f"Applied revisions ({len(plan['adaptation_history'])}): "
            + " | ".join(plan["adaptation_history"])
        )
    for st in plan.get("stages") or []:
        lines.append(
            f"  Stage {st.get('id')} · {st.get('name')} [{st.get('oversight', 'live-verify')}]: {st.get('action')}"
        )
    if status == "pending":
        lines.append("Action required: Press 1 to APPROVE this group run, or 2 to MAKE CHANGES.")
    elif status == "awaiting_changes":
        lines.append("Enter the changes you want applied to the stage-by-stage proposal:")
    elif status == "approved_1":
        lines.append("Approved (1). Ready to materialize and execute in Gemini Group Manager.")
    return "\n".join(lines)


def materialize_group_registry_code(plan: Dict[str, Any], stage_dir: str) -> str:
    stage_entries = []
    for st in plan.get("stages") or []:
        sid = str(st.get("id", "0.0"))
        sname = str(st.get("name", "Stage")).replace('"', "'")
        ov = str(st.get("oversight", "live-verify"))
        entry = (
            "            {"
            + f'"id": "{sid}", "name": "{sname}", "oversight": "{ov}", "ettc_seconds": 20, '
            + f'"cmd": ["bash", "{stage_dir}/{sid}.sh"]'
            + "},"
        )
        stage_entries.append(entry)
    stages_block = "\n".join(stage_entries)
    gid = str(plan.get("id", "p0_next"))
    gname = str(plan.get("name", gid)).replace('"', "'")
    gov = str(plan.get("oversight", "active-sandbox"))
    goal = str(plan.get("goal", "")).replace('"', "'")
    out_lines = [
        "GROUPS = [",
        "    {",
        f'        "id": "{gid}",',
        f'        "name": "{gname}",',
        f'        "oversight": "{gov}",',
        f'        "desc": "{goal}",',
        f'        "what_happens": "Executes {len(stage_entries)} approved stages for {gname}.",',
        '        "why_choice": "User-approved stage-by-stage group run via 1/2 interactive planner.",',
        '        "risk": "Low-to-medium; timestamped backups and AST/py_compile verification.",',
        '        "stages": [',
        stages_block,
        "        ],",
        "    }",
        "]",
    ]
    return "\n".join(out_lines) + "\n"


class InteractiveGroupPlanner:
    def __init__(self, initial_plan: Dict[str, Any]):
        self.plan = copy.deepcopy(initial_plan)
        self.status = "pending"

    def render_prompt(self) -> str:
        return format_stage_by_stage_proposal(self.plan, status=self.status)

    def handle_user_input(self, user_input: str) -> Dict[str, Any]:
        txt = (user_input or "").strip()
        if self.status == "awaiting_changes":
            if not txt:
                return {
                    "status": self.status,
                    "approved": False,
                    "plan": self.plan,
                    "message": "No changes entered. Describe what to add, remove, or rename:",
                }
            self.plan = adapt_group_proposal(self.plan, txt)
            self.status = "pending"
            return {
                "status": self.status,
                "approved": False,
                "plan": self.plan,
                "message": "Proposal updated based on your changes:\n" + self.render_prompt(),
            }

        if txt == "1":
            self.status = "approved_1"
            return {
                "status": self.status,
                "approved": True,
                "plan": self.plan,
                "message": self.render_prompt(),
            }
        if txt == "2":
            self.status = "awaiting_changes"
            return {
                "status": self.status,
                "approved": False,
                "plan": self.plan,
                "message": self.render_prompt(),
            }
        return {
            "status": self.status,
            "approved": False,
            "plan": self.plan,
            "message": "Unrecognized choice. " + self.render_prompt(),
        }
