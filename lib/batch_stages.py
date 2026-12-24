"""Phase 3 Batch Stage Executor: real checks & spec execution."""
from __future__ import annotations

import ast, inspect, sys, time
from pathlib import Path
from typing import Any
import batch_presets as _pre, batch_render as _rnd
_cli, MUT = _pre.run_cli, _pre.MUTATING_ACTIONS


def exec_stage(root: Path, st: dict[str, Any]) -> dict[str, Any]:
    sid, act = str(st.get("id", "?")), str(st.get("action", "")).strip()
    lbl = str(st.get("label", act or "stage"))
    t0 = time.monotonic()
    if st.get("skipped"):
        return {"id": sid, "label": lbl, "action": act, "status": "SKIPPED", "rc": 0, "duration_s": 0.0, "output": str(st.get("skip_reason") or "Skipped.")}
    if str(root / "lib") not in sys.path:
        sys.path.insert(0, str(root / "lib"))
    status, rc, out = "PASS", 0, ""
    try:
        if act == "reflect":
            try:
                import reflection_store as _rs
                m = _rs.build_repo_self_model(root); s = m.get("summary") or {}
                out = f"mods={s.get('module_count', len(m.get('modules') or {}))} orphans={s.get('orphan_count', len(m.get('orphans') or []))} impasses={s.get('impasse_count', len(m.get('impasses') or []))}"
            except Exception:
                rc, out = _cli(root, ["cycle", "reflect"], 30); status = "FAIL" if rc else "PASS"
        elif act == "g1_guard_check":
            import ast_repairs as _ar
            gh = root / "bin" / "gharness.py"
            sha = _ar.compute_g1_sha12(gh.read_text("utf-8", "replace")) if gh.is_file() else ""
            blk = bool(_ar.is_protected_g1_target("bin/gharness.py")) if hasattr(_ar, "is_protected_g1_target") else True
            exp = str(st.get("expect_sha12") or "")
            rc, status = (0, "PASS") if (sha and (not exp or sha == exp)) else (1, "FAIL")
            out = f"g1_sha12={sha or 'MISSING'} protected={blk}"
        elif act == "scan_repo":
            try:
                import repo_scanners as _sc
                ps = inspect.signature(_sc.run_full_repo_scan).parameters
                kw = {"cache": True} if "cache" in ps else ({"use_cache": True} if "use_cache" in ps else {})
                res = dict(_sc.run_full_repo_scan(root, **kw) or {})
                syn, lnt = res.get("syntax") or {}, res.get("lint") or {}
                e, le = len(syn.get("errors") or []), lnt.get("error_count", len(lnt.get("errors") or []))
                out = f"ast={syn.get('ok_count', 0)}/{syn.get('total', 0)} err={e} lint={le} bak={len(res.get('stray_baks') or [])}"
                if e or le:
                    rc, status = 1, "FAIL"
            except Exception:
                rc, out = _cli(root, ["cycle", "scan"], 30); status = "FAIL" if rc else "PASS"
        elif act == "ast_check":
            errs, tot = [], 0
            for sub in ("bin", "lib", "tests"):
                d = root / sub
                for py in (sorted(d.rglob("*.py")) if d.is_dir() else ()):
                    tot += 1
                    try:
                        ast.parse(py.read_text("utf-8", "replace"), filename=str(py))
                    except SyntaxError as e:
                        errs.append(f"{py.relative_to(root)}:{e.lineno}: {e.msg}")
            out = f"ast={tot-len(errs)}/{tot} err={len(errs)}" + ("\n"+"\n".join(errs[:4]) if errs else "")
            if errs:
                rc, status = 1, "FAIL"
        elif act == "doctor":
            import health_audit as _ha
            rep = _ha.run_health_audit(root, run_suite=False)
            ready = bool(rep.get("green_light_ready", rep.get("ready_for_cutover", rep.get("ready", False))))
            failed = list(rep.get("failed_gates") or rep.get("failed") or [])
            if not failed and isinstance(rep.get("gates"), dict):
                failed = [k for k, v in rep["gates"].items() if not (v.get("ok") if isinstance(v, dict) else bool(v))]
            det = rep.get("details") if isinstance(rep.get("details"), dict) else {}
            g1 = rep.get("g1_sha12") or det.get("g1_sha12") or det.get("g1_prefix") or ""
            if not g1:
                import ast_repairs as _ar
                ghp = root / "bin" / "gharness.py"
                g1 = _ar.compute_g1_sha12(ghp.read_text("utf-8", "replace")) if ghp.is_file() else "?"
            out = f"DOCTOR ready={ready} g1={g1} failed={failed}"
            if not ready:
                rc, status = 1, "FAIL"
        elif act == "suite":
            rc, out = _cli(root, ["cycle", "suite"], 45); status = "FAIL" if rc else "PASS"
        elif act == "chain":
            goal = str(st.get("goal") or "verify repository health")
            import multi_cycle_driver as _mc
            ps = inspect.signature(_mc.run_multi_cycle).parameters
            if "dry_run" in ps:
                kw = {"max_cycles": int(st.get("max_cycles") or 1), "dry_run": bool(st.get("dry_run", True))}
                if "apply" in ps:
                    kw["apply"] = bool(st.get("apply", False))
                rep = _mc.run_multi_cycle(root, goal, **kw)
                vd = str(rep.get("overall_verdict") or rep.get("verdict") or "UNKNOWN").upper()
                out = f"CHAIN verdict={vd} cycles={rep.get('cycles_run', len(rep.get('cycles') or []))} stop={rep.get('stop_reason', '')}"
                if vd not in ("PASS", "NO_OP"):
                    rc, status = 1, ("BLOCKED" if vd == "BLOCKED" else "FAIL")
            else:
                rc, out = _cli(root, ["cycle", "plan", goal], 30); status = "FAIL" if rc else "PASS"
        elif act in MUT or act == "run_python":
            import cycle_spec as _cs
            spec = dict(st.get("spec") or {}) if act == "spec" else {
                "goal": lbl, "steps": [{k: v for k, v in st.items() if k not in ("id", "label", "mutating", "skipped", "skip_reason")}]}
            rep = _cs.execute_cycle_spec(root, spec, sandbox_first=bool(st.get("sandbox_first", True)), apply=bool(st.get("apply", True)))
            vd = str(rep.get("overall_verdict") or rep.get("verdict") or "FAIL").upper()
            errs = list(rep.get("failures_and_rollbacks") or rep.get("needs_human_input") or rep.get("human_errors") or rep.get("errors") or [])
            out = f"SPEC verdict={vd} sb={rep.get('sandbox_ok', False)} rb={rep.get('rolled_back', False)}" + ("\n" + "\n".join(map(str, errs[:4])) if errs else "")
            if vd == "BLOCKED":
                rc, status = 1, "BLOCKED"
            elif vd != "PASS":
                rc, status = 1, "FAIL"
        else:
            rc, status, out = 1, "FAIL", f"Unsupported action: {act}"
    except Exception as exc:
        rc, status, out = 1, "FAIL", f"{type(exc).__name__}: {exc}"
    return {"id": sid, "label": lbl, "action": act, "status": status, "rc": rc, "duration_s": round(time.monotonic() - t0, 3), "output": out}


def run_group(root: Path, g: dict[str, Any]) -> dict[str, Any]:
    t0 = time.monotonic()
    res = [exec_stage(root, st) for st in (g.get("stages") or [])]
    cards = [_rnd.render_stage_header(int(g.get("index", 1)))] + [_rnd.render_stage_card(r) for r in res]
    ex = [r for r in res if r["status"] != "SKIPPED"]
    vd = "BLOCKED" if any(r["status"] == "BLOCKED" for r in ex) else ("FAIL" if any(r["status"] == "FAIL" for r in ex) else "PASS")
    return {"index": int(g.get("index", 1)), "id": str(g.get("id", "group")), "title": str(g.get("title", "Group")),
            "duration_s": round(time.monotonic() - t0, 3), "passed": sum(r["status"] == "PASS" for r in ex),
            "total": len(ex), "verdict": vd, "stages": res, "rendered_cards": "\n".join(cards)}
