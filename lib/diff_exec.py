"""Transactional unified-diff executor: preflight, gate, and auto-rollback."""
import ast, difflib, json, subprocess, time
from datetime import datetime, timezone
from pathlib import Path
import payload_guard as guard, engine_config as cfg

def _norm_rel(rel_path, rp):
    raw = str(rel_path or "").replace("\\", "/").lstrip("/")
    if not raw or raw.startswith("/") or ".." in Path(raw).parts:
        return None, None, "invalid_path"
    fp = (rp / raw).resolve()
    try: fp.relative_to(rp.resolve())
    except ValueError: return None, None, "path_escape"
    return raw, fp, ""

def preview_diff(rel_path, new_src, root=None, expected_base_sha12=None):
    rp = cfg.repo_root(root)
    rel, fp, err = _norm_rel(rel_path, rp)
    if err: return {"ok": False, "path": rel_path, "error": err}
    prot, why = guard.is_protected(rel, root=rp)
    if prot: return {"ok": False, "path": rel, "protected": True, "error": f"protected:{why}"}
    ex = fp.is_file()
    old = fp.read_text("utf-8") if ex else ""
    bsha = guard.sha12_text(old) if ex else "MISSING"
    bok = (expected_base_sha12 is None) or (bsha == expected_base_sha12)
    sok, serr = True, ""
    if rel.endswith(".py"):
        try: ast.parse(new_src)
        except SyntaxError as e: sok, serr = False, f"L{e.lineno}:{e.msg}"
    ud = list(difflib.unified_diff(old.splitlines(True), new_src.splitlines(True),
              fromfile=f"a/{rel}" if ex else "/dev/null", tofile=f"b/{rel}", n=2))
    add = sum(1 for l in ud if l.startswith("+") and not l.startswith("+++"))
    rem = sum(1 for l in ud if l.startswith("-") and not l.startswith("---"))
    return {"ok": bok and sok, "path": rel, "existed": ex, "protected": False,
            "base_match": bok, "syntax_ok": sok, "syntax_error": serr,
            "before_sha12": bsha, "after_sha12": guard.sha12_text(new_src),
            "added": add, "removed": rem, "hunks": sum(1 for l in ud if l.startswith("@@")),
            "diff": "".join(ud[:200])}

def plan_from_edits(edits, run_id, root=None):
    rp = cfg.repo_root(root)
    pvs = [preview_diff(e.get("path",""), e.get("new_src",""), root=rp,
           expected_base_sha12=e.get("expected_base_sha12")) for e in edits]
    blk = [p for p in pvs if not p.get("ok")]
    return {"run_id": run_id, "dry_run": True, "all_ok": bool(pvs) and not blk,
            "file_count": len(pvs), "blocked_count": len(blk),
            "total_added": sum(p.get("added",0) for p in pvs),
            "total_removed": sum(p.get("removed",0) for p in pvs), "previews": pvs}

def _restore(snaps):
    restored, removed, errors = [], [], []
    for sn in reversed(snaps):
        fp = sn["fp"]
        try:
            if sn["existed"]:
                fp.parent.mkdir(parents=True, exist_ok=True); fp.write_bytes(sn["bytes"])
                restored.append(sn["rel"])
            elif fp.exists():
                fp.unlink(); removed.append(sn["rel"])
        except OSError as e: errors.append({"path": sn["rel"], "error": str(e)})
    return {"restored": restored, "removed": removed, "errors": errors}

def _audit(rp, run_id, rec):
    sid = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(run_id))[:64] or "tx"
    out = rp / "state/reports/tx" / f"{sid}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=2, sort_keys=True), "utf-8")
    return str(out)

def apply_transaction(edits, run_id, approval_granted=False, gate_fn=None,
                      gate_cmd=None, gate_timeout_s=10, root=None):
    rp = cfg.repo_root(root); ts = datetime.now(timezone.utc).isoformat()
    if not approval_granted:
        rec = {"ok": False, "status": "BLOCKED_APPROVAL", "run_id": run_id, "at": ts, "applied": []}
        rec["audit_path"] = _audit(rp, run_id, rec); return rec
    plan = plan_from_edits(edits, run_id, root=rp)
    if not plan["all_ok"]:
        rec = {"ok": False, "status": "BLOCKED_PREFLIGHT", "run_id": run_id, "at": ts,
               "blocked": [p for p in plan["previews"] if not p.get("ok")], "applied": []}
        rec["audit_path"] = _audit(rp, run_id, rec); return rec
    bdir = rp / "state/reports/backups"; bdir.mkdir(parents=True, exist_ok=True)
    snaps = []
    for e in edits:
        rel, fp, _ = _norm_rel(e["path"], rp); ex = fp.is_file()
        raw = fp.read_bytes() if ex else b""
        if ex: (bdir / f"{fp.name}.tx_{run_id}.bak").write_bytes(raw)
        snaps.append({"rel": rel, "fp": fp, "existed": ex, "bytes": raw})
    applied = []; t0 = time.monotonic()
    try:
        for e, sn in zip(edits, snaps):
            if sn["rel"].endswith(".py"):
                wr = guard.safe_write_py(sn["rel"], e["new_src"], root=rp)
                if not wr.get("ok"): raise RuntimeError(f"write_failed:{sn['rel']}:{wr.get('error')}")
                asha = wr["sha12"]
            else:
                sn["fp"].parent.mkdir(parents=True, exist_ok=True)
                tmp = sn["fp"].with_suffix(sn["fp"].suffix + ".tmp")
                tmp.write_text(e["new_src"], "utf-8"); tmp.replace(sn["fp"])
                asha = guard.sha12_text(e["new_src"])
            applied.append({"path": sn["rel"], "after_sha12": asha})
        if not cfg.guard_v1_and_g1(rp).get("ok"): raise RuntimeError("seal_guard_failed")
        if gate_fn is not None and not bool(gate_fn()): raise RuntimeError("gate_fn_failed")
        grc = None
        if gate_cmd:
            pr = subprocess.run(list(gate_cmd), cwd=str(rp), capture_output=True, text=True, timeout=gate_timeout_s)
            grc = pr.returncode
            if grc != 0: raise RuntimeError(f"gate_cmd_rc={grc}")
        rec = {"ok": True, "status": "COMMITTED", "run_id": run_id, "at": ts,
               "duration_ms": round((time.monotonic()-t0)*1000, 1), "applied": applied,
               "gate_rc": grc, "total_added": plan["total_added"], "total_removed": plan["total_removed"]}
    except Exception as exc:
        rec = {"ok": False, "status": "ROLLED_BACK", "run_id": run_id, "at": ts,
               "error": str(exc), "rollback": _restore(snaps), "applied_before_rollback": applied}
    rec["audit_path"] = _audit(rp, run_id, rec); return rec
