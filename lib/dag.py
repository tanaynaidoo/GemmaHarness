"""DAG helpers & approved-run execution for Cycle 2.0."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Callable
import approval_queue as aq, brain_db as db, engine_config as cfg

def normalize_steps(planned: list[dict[str, Any]], raw_steps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    raws = list(raw_steps or [])
    out = []
    for i, s in enumerate(planned):
        rs = raws[i] if i < len(raws) and isinstance(raws[i], dict) else {}
        d = dict(s)
        d["depends_on"] = [int(x) for x in (rs.get("depends_on") or s.get("depends_on") or [])]
        d["timeout_s"] = float(rs.get("timeout_s") or s.get("timeout_s") or 12.0)
        d["stop_on_fail"] = bool(rs["stop_on_fail"]) if "stop_on_fail" in rs else True
        out.append(d)
    return out

def topo_order(steps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[int]]:
    by_seq = {int(s["seq"]): s for s in steps}
    deps = {int(s["seq"]): list({int(d) for d in (s.get("depends_on") or []) if int(d) in by_seq}) for s in steps}
    indeg = {k: len(v) for k, v in deps.items()}
    rev = {k: [] for k in by_seq}
    for k, vs in deps.items():
        for d in vs: rev[d].append(k)
    ready = sorted(k for k, v in indeg.items() if v == 0)
    ordered = []
    while ready:
        cur = ready.pop(0); ordered.append(by_seq[cur])
        for nxt in sorted(rev[cur]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0: ready.append(nxt); ready.sort()
    return ordered, sorted(k for k, v in indeg.items() if v > 0)

def execute_approved_run(run_id: str, run_fn: Callable[..., dict[str, Any]],
                         executor: Callable[..., Any] | None = None, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); aq.init_queue(rp)
    with db.connect(rp) as c:
        items = [dict(r) for r in c.execute("SELECT * FROM approval_queue WHERE run_id=? ORDER BY step_seq ASC", (str(run_id),)).fetchall()]
    if not items:
        return {"ok": False, "status": "NOT_FOUND", "run_id": run_id, "consumed": []}
    bad = [it["approval_id"] for it in items if it["status"] != "approved"]
    if bad:
        return {"ok": False, "status": "AWAITING_APPROVAL", "run_id": run_id, "unapproved": bad, "consumed": []}
    res = run_fn(goal=f"approved:{run_id}", steps=[json.loads(it["payload_json"]) for it in items],
                 executor=executor, approval_granted=True, mode="cycle_v2_approved", root=rp)
    cons = []
    if res["status"] == "PASS":
        for it in items:
            aq.decide(it["approval_id"], "consumed", f"executed:{res['run_id']}", root=rp)
            cons.append(it["approval_id"])
    return {"ok": res["status"] == "PASS", "status": res["status"], "run_id": run_id,
            "exec_run_id": res["run_id"], "consumed": cons, "cycle": res}
