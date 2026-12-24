"""Phase 3 grounded offline cycle planner: converts NL intent + reflection + scan into safe CycleSpecs."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import cycle_spec as _cs
import nl_intent as _nli
import reflection_store as _rfs
import repo_scanners as _ps


def _resolve_repo_paths(rp: Path, files: list[str]) -> tuple[list[str], list[str]]:
    found, missing = [], []
    for raw in files:
        rel = raw.lstrip("./")
        p = (rp / rel).resolve()
        if p.is_file() and str(p).startswith(str(rp)):
            found.append(p.relative_to(rp).as_posix())
            continue
        hits = [m.relative_to(rp).as_posix() for m in rp.glob(f"**/{Path(rel).name}") if m.is_file() and "backups" not in m.parts and "state" not in m.parts]
        if len(hits) == 1:
            found.append(hits[0])
        else:
            missing.append(raw)
    return sorted(set(found)), missing


def plan_coding_goal(root: str | Path, goal: str, apply: bool | None = None) -> dict[str, Any]:
    rp = Path(root).expanduser().resolve()
    parsed = _nli.parse_coding_intent(goal)
    pkt = _rfs.build_reflection_packet(rp, query=goal)
    scan = _ps.run_full_repo_scan(rp, use_cache=True)

    resolved, missing = _resolve_repo_paths(rp, parsed["files"])
    should_apply = parsed["apply"] if apply is None else bool(apply)
    intent = parsed["intent"]
    qs = list(parsed["clarification_questions"])
    honesty: list[str] = []
    steps: list[dict[str, Any]] = []
    criteria = ["Frozen G1 sha12 intact", "Zero active AST/syntax errors"]
    status = "READY"

    if any(_cs.is_protected_g1_target(f) for f in resolved):
        honesty.append("Target bin/gharness.py holds Frozen G1; edits inside G1_GUARD_AND_EDITOR_BEGIN..END are blocked.")
    if missing and intent not in ("test", "repair"):
        qs.append(f"Target file(s) not found or ambiguous: {', '.join(missing)}")

    if intent == "unclear" or parsed["needs_clarification"] or qs:
        status = "NEEDS_CLARIFICATION"
    elif intent == "scan":
        steps = [{"action": "scan_repo"}]
        criteria.append("Repo syntax, lint, hygiene, and Frozen G1 verified")
    elif intent == "test":
        targets = [f for f in resolved if f.startswith("tests/")]
        if not targets and (rp / "tests" / "run_suite.py").is_file():
            targets = ["tests/run_suite.py"]
        if not targets:
            status = "NEEDS_CLARIFICATION"
            qs.append("No test script found; specify a file under tests/.")
        else:
            steps = [{"action": "run_python", "target": t} for t in targets] + [{"action": "scan_repo"}]
            criteria.append(f"Passed: {', '.join(targets)}")
    elif intent == "repair":
        errs = scan.get("syntax", {}).get("errors", [])
        err_files = sorted({str(e.get("file", "")) for e in errs if e.get("file")})
        targets = [f for f in resolved if f] or err_files
        if not targets:
            status = "NO_OP"
            honesty.append("Live scan found 0 syntax errors; no deterministic AST repairs needed.")
            steps = [{"action": "scan_repo"}]
        else:
            for tf in targets:
                if _cs.is_protected_g1_target(tf):
                    status = "BLOCKED"
                    qs.append(f"Refusing automatic repair on Frozen G1 file: {tf}")
                else:
                    steps.append({"action": "ast_repair", "target": tf})
            if status == "READY":
                steps.append({"action": "scan_repo"})
                criteria.append(f"Repaired {len(targets)} file(s) and verified clean scan")
    elif intent == "audit":
        steps = [{"action": "scan_repo"}]
        honesty.append(f"Grounded: mods={pkt['self_model']['module_count']} orphans={pkt['self_model']['orphan_count']} open_impasses={len(pkt['sqlite']['open_impasses'])}.")
    else:
        if not resolved and not pkt["sqlite"]["symbol_hits"]:
            status = "NEEDS_CLARIFICATION"
            qs.append(f"Cannot generate {intent} edits offline without specific target file or patch spec.")
        else:
            steps = [{"action": "scan_repo"}]
            honesty.append(f"Prepared pre-flight for intent='{intent}' on {resolved or ['symbol_hits']}; supply patch anchors to mutate.")

    spec = {"goal": goal, "steps": steps or [{"action": "scan_repo"}]}
    val = _cs.validate_cycle_spec(rp, spec)
    val_ok, val_errs = (bool(val[0]), list(val[1]) + (list(val[2]) if len(val) > 2 else [])) if isinstance(val, tuple) else (bool(val.get("ok")), list(val.get("errors", [])))
    if not val_ok:
        status = "BLOCKED"
        honesty.extend(val_errs)

    return {
        "status": status, "goal": goal, "mode": pkt["mode"], "intent": parsed,
        "resolved_files": resolved, "missing_files": missing, "apply_requested": should_apply,
        "cycle_spec": spec, "spec_valid": val_ok, "success_criteria": criteria,
        "clarification_questions": qs, "honesty_notes": honesty,
        "context_summary": {
            "modules": pkt["self_model"]["module_count"], "orphans": pkt["self_model"]["orphan_count"],
            "open_impasses": len(pkt["sqlite"]["open_impasses"]),
            "syntax_errors": len(scan.get("syntax", {}).get("errors", [])),
            "lint_issues": scan.get("lint", {}).get("issue_count", 0),
        },
    }


def execute_coding_goal(root: str | Path, goal: str, apply: bool | None = None, sandbox_first: bool = True) -> dict[str, Any]:
    plan = plan_coding_goal(root, goal, apply=apply)
    if plan["status"] in ("NEEDS_CLARIFICATION", "BLOCKED"):
        return {"overall_verdict": plan["status"], "plan": plan, "execution": None, "needs_human_input": plan["clarification_questions"] or plan["honesty_notes"]}
    res = _cs.execute_cycle_spec(root, plan["cycle_spec"], sandbox_first=sandbox_first, apply=plan["apply_requested"])
    return {"overall_verdict": res["overall_verdict"], "plan": plan, "execution": res, "needs_human_input": res.get("needs_human_input", [])}
