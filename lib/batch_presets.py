"""Phase 3 Batch Presets & JSON Spec Normalization."""
from __future__ import annotations

import json, subprocess, sys
from pathlib import Path
from typing import Any

MUTATING_ACTIONS = {"write_file", "patch_anchor", "ast_repair", "remove_file", "spec"}

def run_cli(root: Path, args: list[str], to: int = 40) -> tuple[int, str]:
    gh = root / "bin" / "gharness.py"
    if not gh.is_file(): return 1, f"missing {gh}"
    try: r = subprocess.run([sys.executable, str(gh)] + args, cwd=str(root), capture_output=True, text=True, timeout=to)
    except subprocess.TimeoutExpired: return 124, f"timeout after {to}s"
    return int(r.returncode), (r.stdout or "").strip() or ((r.stderr or "").strip().splitlines() or [""])[-1]


def _norm(raw_groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for gi, g in enumerate(raw_groups, 1):
        sts = []
        for si, s in enumerate(g.get("stages") or [], 1):
            a = str(s.get("action", "")).strip()
            st = dict(s)
            st.update({"id": str(s.get("id") or f"{gi}.{si}"), "label": str(s.get("label") or a or f"stage_{si}"),
                       "mutating": bool(s.get("mutating", a in MUTATING_ACTIONS)), "skipped": bool(s.get("skipped", False))})
            sts.append(st)
        out.append({"index": gi, "id": str(g.get("id") or f"group_{gi}"), "title": str(g.get("title") or g.get("id") or f"Group {gi}"),
                    "stages": sts, "revision_note": str(g.get("revision_note") or "")})
    return out


def build_preset_groups(arg: str = "audit") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    s = (arg or "audit").strip()
    opts = {"auto_approve": False, "debug": False, "continue_on_fail": False}
    data = None
    if s.startswith("{") or s.startswith("["):
        data = json.loads(s)
    elif s.endswith(".json") and Path(s).expanduser().is_file():
        data = json.loads(Path(s).expanduser().read_text(encoding="utf-8"))
    if data is not None:
        if isinstance(data, list):
            return _norm(data), opts
        if isinstance(data, dict):
            for k in opts:
                if k in data:
                    opts[k] = bool(data[k])
            if "groups" in data:
                return _norm(list(data["groups"])), opts
            if "steps" in data:
                return _norm([{"id": str(data.get("id") or "custom_spec"), "title": str(data.get("goal") or "Custom Spec"),
                               "stages": [{"action": "spec", "label": str(data.get("goal") or "cycle_spec"), "mutating": True,
                                           "spec": data, "apply": bool(data.get("apply", True)), "sandbox_first": bool(data.get("sandbox_first", True))}]}]), opts
        raise ValueError("Invalid cycle batch JSON payload (expected groups[] or steps[]).")
    k = s.lower()
    if k == "suite":
        raw = [{"id": "suite_verify", "title": "Suite & Doctor", "stages": [{"action": "g1_guard_check"}, {"action": "suite", "label": "p3_suite"}, {"action": "doctor"}]}]
    elif k == "verify":
        raw = [{"id": "quick_verify", "title": "Quick Verify", "stages": [{"action": "scan_repo"}, {"action": "ast_check"}, {"action": "g1_guard_check"}, {"action": "doctor"}]}]
    else:
        raw = [
            {"id": "audit_core", "title": "Core Integrity Audit", "stages": [{"action": "reflect"}, {"action": "g1_guard_check"}, {"action": "scan_repo"}, {"action": "ast_check"}]},
            {"id": "audit_suite", "title": "Suite & Doctor", "stages": [{"action": "suite", "label": "p3_suite"}, {"action": "doctor"}]},
            {"id": "audit_chain", "title": "Multi-Cycle Dry Run", "stages": [{"action": "chain", "label": "chain_dry_run", "goal": "verify repository health", "max_cycles": 1, "dry_run": True}]},
        ]
    return _norm(raw), opts


def apply_revision(group: dict[str, Any], rev: str) -> str:
    low = rev.lower().strip()
    if any(w in low for w in {'cancel','stop','abort','quit','exit','q'}):
        return "cancel"
    notes = []
    if any(k in low for k in ("read-only", "readonly", "no write", "no-write", "skip mut")):
        n = 0
        for st in group.get("stages") or []:
            if st.get("mutating") and not st.get("skipped"):
                st["skipped"] = True
                st["skip_reason"] = "Skipped: read-only revision."
                n += 1
        notes.append(f"read-only ({n} mutating skipped)")
    if "skip " in low:
        tok = low.split("skip ", 1)[1].split()[0].strip(",.")
        n = 0
        for st in group.get("stages") or []:
            hay = f"{st.get('id', '')} {st.get('label', '')} {st.get('action', '')}".lower()
            if tok in hay and not st.get("skipped"):
                st["skipped"] = True
                st["skip_reason"] = f"Skipped by revision ({tok})."
                n += 1
        if n:
            notes.append(f"skipped '{tok}' ({n})")
    group["revision_note"] = "; ".join(notes) if notes else f"noted: {rev}"
    return "revised"


