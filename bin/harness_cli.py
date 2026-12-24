#!/usr/bin/env python3
"""Standalone offline CLI for GemmaHarness v2 (SQLite Local Language Model & Cycle v2)."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

RP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RP / "lib"))
import brain_db as db
import cycle_runtime as cyc
import nl_parser as nlp
import repo_graph as graph
import thinking_center as tc
import engine_config as cfg

def _out(obj: dict | list, text: str, as_json: bool) -> None:
    print(json.dumps(obj, indent=2) if as_json else text)

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="harness_cli", description="GemmaHarness v2 Offline SQLite LLM CLI")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_th = sub.add_parser("think"); p_th.add_argument("prompt", nargs="+")
    p_pa = sub.add_parser("parse"); p_pa.add_argument("prompt", nargs="+")
    sub.add_parser("gaps")
    sub.add_parser("impasses")
    sub.add_parser("playbooks")
    sub.add_parser("seal")
    p_db = sub.add_parser("db"); p_db.add_argument("action", nargs="?", default="status", choices=["status", "maintain"])
    p_cy = sub.add_parser("cycle"); p_cy.add_argument("action", nargs="?", default="audit", choices=["audit", "plan", "status"])
    p_cy.add_argument("goal", nargs="*")
    a = ap.parse_args(argv)
    db.init_db(RP)

    if a.cmd == "think":
        pkt = tc.think(" ".join(a.prompt), root=RP)
        _out(pkt, tc.render_thought(pkt), a.json); return 0
    if a.cmd == "parse":
        p = nlp.parse_prompt(" ".join(a.prompt), root=RP)
        _out(p, f"INTENT={p['intent']} CONF={p['confidence']:.2f} AMB={p['ambiguous']} APP={p['requires_approval']} TRACE={len(p['match_trace'])}", a.json); return 0
    if a.cmd == "gaps":
        st = graph.scan_and_index(RP); gs = graph.top_gaps(RP, 10)
        lines = [f"GAPS files={st['files']} syms={st['symbols']} total_open={len(gs)}"]
        lines += [f"  - [{g['severity']}] {g['gap_key']}: {g['suggested_build']}" for g in gs]
        _out({"scan": st, "gaps": gs}, "\n".join(lines), a.json); return 0
    if a.cmd == "impasses":
        with db.connect(RP) as con:
            rows = [dict(r) for r in con.execute("SELECT signature,recurrence_count,confidence_after,proposed_system,status FROM impasse_log ORDER BY recurrence_count DESC LIMIT 10").fetchall()]
        lines = [f"IMPASSES count={len(rows)}"] + [f"  - {r['signature']} ({r['recurrence_count']}x) -> {r['proposed_system']}" for r in rows]
        _out(rows, "\n".join(lines), a.json); return 0
    if a.cmd == "playbooks":
        with db.connect(RP) as con:
            rows = [dict(r) for r in con.execute("SELECT playbook_id,intent,prior_conf,requires_approval,runs_ok,runs_fail,title FROM playbooks ORDER BY intent,playbook_id").fetchall()]
        lines = [f"PLAYBOOKS count={len(rows)}"] + [f"  - {r['playbook_id']} [{r['intent']}] conf={r['prior_conf']:.2f} app={bool(r['requires_approval'])} :: {r['title']}" for r in rows]
        _out(rows, "\n".join(lines), a.json); return 0
    if a.cmd == "seal":
        s = cfg.guard_v1_and_g1(RP)
        _out(s, f"SEAL ok={s['ok']} v1_ok={s['v1_ok']} files={s.get('v1_files')} g1_ok={s['g1_ok']} marker={s.get('g1_marker')}", a.json)
        return 0 if s["ok"] else 1
    if a.cmd == "db":
        res = db.maintain_db(RP) if a.action == "maintain" else db.db_stats(RP)
        _out(res, f"DB_STATUS integrity={res['integrity']} bytes={res['bytes']} counts={res['counts']}", a.json); return 0
    if a.cmd == "cycle":
        if a.action == "plan":
            pkt = tc.think(" ".join(a.goal) or "plan next gemmaharness improvement", root=RP)
            _out(pkt["plan"], tc.render_thought(pkt), a.json); return 0
        if a.action == "status":
            with db.connect(RP) as con:
                rows = [dict(r) for r in con.execute("SELECT run_id,goal,status,confidence,created_at FROM cycle_runs ORDER BY created_at DESC LIMIT 8").fetchall()]
            _out(rows, f"CYCLE_V2_RUNS count={len(rows)}", a.json); return 0
        res = cyc.run_audit_cycle(" ".join(a.goal) or "p4 full audit", root=RP)
        lines = [f"CYCLE_V2 {res['run_id']} status={res['status']} conf={res['confidence']:.2f}"]
        lines += [f"  {s['seq']}. [{s['status']}] {s['action']} ({s['conf']:.2f}) {s['msg']}" for s in res["steps"]]
        _out(res, "\n".join(lines), a.json)
        return 0 if res["status"] == "PASS" else 1
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
