"""P4 Pillar #4: Outcome feedback loop & verified-recipe promotion."""
from __future__ import annotations
import hashlib, json, sqlite3
from pathlib import Path
from typing import Any
import reports as rep, skill_store as st

DEFAULT_ROOT = Path.home() / "Gemini" / "harness"
VERIFIED = ("applied_verified", "verified", "promoted_ok")
IMPASSE_N = 2


def _ro(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def _rows_ro(db: Path, tbl: str, limit: int = 200) -> tuple[list[dict[str, Any]], bool]:
    if not db.exists():
        return [], False
    c = _ro(db)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
            return [], False
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()]
        oc = "id" if "id" in cols else "rowid"
        rs = c.execute(f"SELECT * FROM {tbl} ORDER BY {oc} DESC LIMIT ?", (limit + 1,)).fetchall()
        return [dict(r) for r in rs[:limit]], len(rs) > limit
    finally:
        c.close()


def _pick(r: dict[str, Any], ks: tuple[str, ...], d: Any = "") -> Any:
    for k in ks:
        v = r.get(k)
        if v is not None and v != "":
            return v
    return d


def _frozen(root: Path) -> set[str]:
    out = {"bin/gharness.py"}
    mf = root / "config" / "core_manifest.json"
    if mf.exists():
        try:
            fs = json.loads(mf.read_text(encoding="utf-8")).get("files", {})
            out.update(str(k) for k in (fs.keys() if isinstance(fs, dict) else fs))
        except (OSError, ValueError):
            pass
    return out


def summarize_feedback(root: Path | None = None, limit: int = 100) -> dict[str, Any]:
    base = Path(root) if root else DEFAULT_ROOT
    cs = base / "state" / "p4" / "cycle_state.sqlite"
    runs, rtr = _rows_ro(cs, "cycle_runs", limit)
    buds, _ = _rows_ro(cs, "failure_budget", limit)
    suites, str_ = _rows_ro(base / "state" / "p4" / "test_ledger.sqlite", "suite_runs", 500)
    by_s, vn = {}, 0
    for r in runs:
        s = str(_pick(r, ("status", "outcome", "state"), "unknown"))
        by_s[s] = by_s.get(s, 0) + 1
        vn += s in VERIFIED
    imp = []
    for b in buds:
        fn = int(_pick(b, ("fail_count", "failures", "attempts", "count"), 0) or 0)
        if fn >= IMPASSE_N:
            imp.append({"target": str(_pick(b, ("target_rel", "target", "target_path", "key"), "")),
                        "failures": fn, "reason": str(_pick(b, ("error_sig", "last_reason", "reason", "error"), ""))})
    lok: dict[str, bool] = {}
    for s in reversed(suites):
        sn = str(_pick(s, ("suite", "name"), ""))
        if sn:
            lok[sn] = bool(_pick(s, ("ok",), 0))
    return {"total_runs": len(runs), "runs_truncated": rtr, "by_status": by_s,
            "verified_candidates": vn, "impasse_targets": imp, "suites_seen": len(lok),
            "suites_truncated": str_, "bad_suites": sorted(k for k, v in lok.items() if not v)}


def promote_verified_recipes(root: Path | None = None, *, bank: str = "recipes_repair",
                             dry_run: bool = False, source_cycle: str = "p4_feedback",
                             limit: int = 100) -> dict[str, Any]:
    base = Path(root) if root else DEFAULT_ROOT
    runs, rtr = _rows_ro(base / "state" / "p4" / "cycle_state.sqlite", "cycle_runs", limit)
    frz, bex = _frozen(base), any((base / "state" / "p4" / sub / f"{bank}.sqlite").exists() for sub in ("", "skills"))
    prom, skip = [], []
    for r in runs:
        if str(_pick(r, ("status", "outcome", "state"), "")) not in VERIFIED:
            continue
        tgt = str(_pick(r, ("target_rel", "target", "target_path"), "")).strip()
        dag = str(_pick(r, ("dag_id", "dag", "plan_dag"), "manual")).strip()
        sm = str(_pick(r, ("impasse_reason", "summary", "note", "reason", "detail"), f"Verified fix on {tgt}" if tgt else "")).strip()
        if not tgt or not sm:
            skip.append({"reason": "missing_target_or_summary", "target": tgt}); continue
        if tgt in frz:
            skip.append({"reason": "frozen_target_blocked", "target": tgt}); continue
        rid = "prom_" + hashlib.sha256(f"{tgt}|{dag}|{sm}".encode()).hexdigest()[:10]
        if bex and st.get_entry(bank, rid, root=base) is not None:
            skip.append({"reason": "already_promoted", "id": rid, "target": tgt}); continue
        prom.append({"id": rid, "title": f"Verified fix: {tgt} ({dag})"[:100], "category": "promoted_fix",
                     "severity": "info", "tags": f"promoted,verified,{dag}", "signal_kind": "keyword",
                     "signal_pattern": Path(tgt).name, "body": f"Verified v2 fix on {tgt} via {dag}. Summary: {sm}",
                     "example": f"Target={tgt} DAG={dag}", "verify_hint": str(_pick(r, ("verify_suite", "suite"), "unittest")),
                     "source": "feedback_promote"})
    if prom and not dry_run:
        st.ensure_bank(bank, domain="recipes_repair", description="Verified repair recipes & promoted fixes", tags="recipes,repair,promoted,p4", root=base)
        st.upsert_entries(bank, prom, root=base)
    res = {"ok": True, "dry_run": dry_run, "runs_scanned": len(runs), "runs_truncated": rtr,
           "promoted_count": len(prom), "promoted_ids": [x["id"] for x in prom],
           "skipped_count": len(skip), "skipped": skip}
    if not dry_run:
        rep.record_report("feedback_promote", f"Feedback promotion: +{len(prom)} recipes",
                          f"scanned={len(runs)} promoted={len(prom)} skipped={len(skip)} trunc={rtr}",
                          scope=bank, severity="info", payload=res, source_cycle=source_cycle, root=base)
    return res
