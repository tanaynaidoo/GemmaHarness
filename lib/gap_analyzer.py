"""GemmaHarness v2 subsystem gap clustering, roadmap & human approval governance."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import brain_db as db
import engine_config as cfg

def _subsystem(gap_key: str) -> str:
    body = gap_key.split(":", 1)[1] if ":" in gap_key else gap_key
    name = Path(body).stem
    parts = name.split("_")
    return "_".join(parts[:2]) if len(parts) >= 2 and parts[0] in ("p1","p2","p3","p4","g36","config","debug") else parts[0]

def build_roadmap(root: Path | None = None, limit: int = 8) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    db.init_db(rp)
    with db.connect(rp) as con:
        rows = [dict(r) for r in con.execute(
            "SELECT gap_key,category,severity,evidence,suggested_build,score,status FROM capability_gaps ORDER BY score DESC"
        ).fetchall()]
    clusters: dict[str, dict[str, Any]] = {}
    counts = {"proposed": 0, "approved": 0, "dismissed": 0, "built": 0}
    for r in rows:
        st = r["status"] if r["status"] in counts else "proposed"
        counts[st] += 1
        if st in ("dismissed", "built"):
            continue
        sub = _subsystem(r["gap_key"])
        c = clusters.setdefault(sub, {"subsystem": sub, "count": 0, "max_score": 0.0, "cats": set(), "samples": []})
        c["count"] += 1
        c["max_score"] = max(c["max_score"], float(r["score"]))
        c["cats"].add(r["category"])
        if len(c["samples"]) < 2:
            c["samples"].append(r["gap_key"])
    ranked = sorted(clusters.values(), key=lambda x: (-x["max_score"], -x["count"], x["subsystem"]))
    out = [{"subsystem": c["subsystem"], "count": c["count"], "max_score": round(c["max_score"], 2),
            "categories": sorted(c["cats"]), "samples": c["samples"]} for c in ranked[:limit]]
    return {"engine": cfg.ENGINE_ID, "status_counts": counts, "total_clusters": len(ranked), "clusters": out}

def set_gap_status(gap_key: str, status: str, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    st = status.strip().lower()
    if st not in ("proposed", "approved", "dismissed", "built"):
        return {"ok": False, "error": f"invalid status: {status}"}
    with db.connect(rp) as con:
        cur = con.execute("UPDATE capability_gaps SET status=?, updated_at=? WHERE gap_key=?", (st, db.utc_now(), gap_key))
        if cur.rowcount == 0:
            return {"ok": False, "error": f"unknown gap_key: {gap_key}"}
    return {"ok": True, "gap_key": gap_key, "status": st}
