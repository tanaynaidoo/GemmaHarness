"""Phase 3 baseline manifest & truth-gate verifier (never alters Cycle v1 seal)."""
import hashlib, json
from datetime import datetime, timezone
from pathlib import Path
import self_model as sm, suite_runner as sr, engine_config as cfg

def manifest_path(root=None):
    return cfg.repo_root(root) / "config" / "phase3_manifest.json"

def _hash_p4_files(rp):
    out = {}
    for f in sorted((rp / "lib").glob("p4_*.py")):
        out[f"lib/{f.name}"] = hashlib.sha256(f.read_bytes()).hexdigest()[:12]
    return out

def evaluate_gate(root=None):
    rp = cfg.repo_root(root)
    g = cfg.guard_v1_and_g1(rp)
    ls = sr.ledger_summary(rp)
    rep = sm.build_self_model(rp, guard_cache=g)
    blockers = []
    if not g.get("ok"): blockers.append("v1_or_g1_guard_failed")
    if ls["failing"]: blockers.append(f"failing_suites={ls['failing']}")
    if ls["never_run"]: blockers.append(f"never_run={ls['never_run']}")
    if rep["missing_tables"]: blockers.append(f"missing_tables={rep['missing_tables']}")
    if rep["missing_seed_shas"]: blockers.append(f"missing_seed_shas={rep['missing_seed_shas']}")
    if rep["false_pos_untested"]: blockers.append(f"false_pos_untested={rep['false_pos_untested']}")
    if rep["unindexed_modules"]: blockers.append(f"unindexed={len(rep['unindexed_modules'])}")
    bad_sub = [k for k, v in rep["subsystems"].items() if not v]
    if bad_sub: blockers.append(f"bad_subsystems={bad_sub}")
    return {
        "ok": not blockers, "blockers": blockers, "guard": g,
        "ledger": ls, "self_model": {
            "brain_health": rep["brain_health"], "repo_coverage": rep["repo_coverage"],
            "subsystems_ok": sum(1 for v in rep["subsystems"].values() if v),
            "subsystems_total": len(rep["subsystems"]),
            "high_gaps": rep["pending_approvals"]["high_sev_gaps"],
            "tot_gaps": rep["pending_approvals"]["proposed_gaps"],
        },
        "files": _hash_p4_files(rp),
    }

def save_manifest(root=None):
    rp = cfg.repo_root(root)
    ev = evaluate_gate(rp)
    if not ev["ok"]:
        return {"ok": False, "saved": False, "blockers": ev["blockers"]}
    doc = {
        "phase": "phase3_baseline", "engine": cfg.ENGINE_ID,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "v1_files": ev["guard"].get("v1_files"), "g1_marker": ev["guard"].get("g1_marker"),
        "file_count": len(ev["files"]), "files": ev["files"],
        "ledger_passing": ev["ledger"]["passing"],
        "ledger_total_suites": ev["ledger"]["total_suites"],
        "ledger_tests": ev["ledger"]["total_tests_last"],
        "self_model": ev["self_model"],
    }
    mp = manifest_path(rp); mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(doc, indent=2, sort_keys=True), "utf-8")
    return {"ok": True, "saved": True, "path": str(mp), "file_count": len(ev["files"]),
            "ledger_passing": doc["ledger_passing"], "suites": doc["ledger_total_suites"]}

def verify_manifest(root=None):
    rp = cfg.repo_root(root); mp = manifest_path(rp)
    if not mp.is_file(): return {"ok": False, "error": "manifest_missing"}
    doc = json.loads(mp.read_text("utf-8"))
    want = doc.get("files", {}); got = _hash_p4_files(rp)
    drifted = sorted(k for k in want if k in got and want[k] != got[k])
    missing = sorted(k for k in want if k not in got)
    added = sorted(k for k in got if k not in want)
    return {"ok": not drifted and not missing, "drifted": drifted, "missing": missing,
            "added": added, "checked": len(want)}
