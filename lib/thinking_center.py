"""GemmaHarness v2 6-stage thinking pipeline v1.2 (KB-grounded + session memory)."""
from __future__ import annotations
import json, uuid
from pathlib import Path
from typing import Any
import brain_db as db
import knowledge_kb as kb
import nl_parser as nlp
import repo_graph as graph
import engine_config as cfg

def last_thought(root: Path | None = None) -> dict[str, Any] | None:
    rp = cfg.repo_root(root); db.init_db(rp)
    with db.connect(rp) as con:
        r = con.execute("SELECT value FROM meta WHERE key='last_thought_id'").fetchone()
        if not r: return None
        row = con.execute("SELECT packet_json FROM thoughts WHERE thought_id=?", (r[0],)).fetchone()
        return json.loads(row[0]) if row else None

def think(prompt: str, root: Path | None = None, sync_graph: bool = True) -> dict[str, Any]:
    rp = cfg.repo_root(root); db.init_db(rp); kb.init_kb(rp)
    tid, now = f"th_{uuid.uuid4().hex[:10]}", db.utc_now()
    parsed = nlp.parse_prompt(prompt, root=rp)
    seal = cfg.guard_v1_and_g1(rp)
    gstat = graph.scan_and_index(rp) if sync_graph else {"skipped": True}
    gaps = graph.top_gaps(rp, limit=6)
    kb_hits = kb.lookup_knowledge(prompt, root=rp, limit=3)
    with db.connect(rp) as con:
        impasses = [dict(r) for r in con.execute("SELECT signature,recurrence_count,proposed_system FROM impasse_log ORDER BY recurrence_count DESC LIMIT 5").fetchall()]
        pbs = [dict(r) for r in con.execute("SELECT playbook_id,intent,title,steps_json,checks_json,risk_level,requires_approval,prior_conf FROM playbooks WHERE intent=? ORDER BY prior_conf DESC", (parsed["intent"],)).fetchall()]
        if not pbs:
            pbs = [dict(r) for r in con.execute("SELECT playbook_id,intent,title,steps_json,checks_json,risk_level,requires_approval,prior_conf FROM playbooks WHERE intent='propose'").fetchall()]

    options = [{"playbook_id": pb["playbook_id"], "title": pb["title"], "steps": json.loads(pb["steps_json"]),
                "checks": json.loads(pb["checks_json"]), "risk_level": pb["risk_level"],
                "requires_approval": bool(pb["requires_approval"] or parsed["requires_approval"]),
                "score": round(float(pb["prior_conf"]), 3)} for pb in pbs[:3]]
    critique = [
        {"check": "v1_seal_integrity", "status": "PASS" if seal["v1_ok"] else "BLOCK", "detail": f"files={seal.get('v1_files')} bad={seal.get('v1_bad')}"},
        {"check": "g1_frozen_boundary", "status": "PASS" if seal["g1_ok"] else "BLOCK", "detail": f"marker={seal.get('g1_marker')}"},
        {"check": "intent_clarity", "status": "WARN" if parsed["ambiguous"] else "PASS", "detail": f"intent={parsed['intent']} conf={parsed['confidence']:.2f}"},
        {"check": "approval_gate", "status": "WARN" if options[0]["requires_approval"] else "PASS", "detail": "Human approval required." if options[0]["requires_approval"] else "Read-only."},
    ]
    if kb_hits["topics"] and kb_hits["topics"][0]["gotchas"]:
        critique.append({"check": "kb_gotcha", "status": "INFO", "detail": kb_hits["topics"][0]["gotchas"][0]})
    if impasses and int(impasses[0]["recurrence_count"]) >= 2:
        critique.append({"check": "recurring_impasse", "status": "WARN", "detail": f"{impasses[0]['signature']} ({impasses[0]['recurrence_count']}x)"})

    status = "BLOCKED" if any(c["status"] == "BLOCK" for c in critique) else ("NEEDS_CLARIFICATION" if parsed["clarifying_questions"] else "PLAN_READY")
    plan = {"schema": "cycle_v2_plan", "version": cfg.VERSION, "engine": cfg.ENGINE_ID,
            "playbook_id": options[0]["playbook_id"], "requires_human_approval": options[0]["requires_approval"],
            "autonomous_write_allowed": False, "steps": options[0]["steps"],
            "kb_howto": kb_hits["howtos"][0]["howto_id"] if kb_hits["howtos"] else None,
            "target_scope": parsed["target_files"] or parsed["target_modules"] or ["<repo-wide read-only>"]}
    pkt = {"thought_id": tid, "created_at": now, "engine": cfg.ENGINE_ID, "version": cfg.VERSION,
           "status": status, "prompt": prompt, "parse": parsed,
           "ground": {"seal": seal, "graph": gstat, "open_gaps": len(gaps), "impasses": len(impasses), "kb": kb_hits},
           "options": options, "critique": critique,
           "proposed_builds": [{"gap_key": g["gap_key"], "severity": g["severity"], "suggested_build": g["suggested_build"], "score": g["score"]} for g in gaps[:4]],
           "plan": plan}
    with db.connect(rp) as con:
        con.execute("INSERT INTO thoughts VALUES (?,?,?,?,?,?,?,?)", (tid, now, cfg.ENGINE_ID, prompt, parsed["intent"], float(parsed["confidence"]), status, json.dumps(pkt)))
        con.execute("INSERT OR REPLACE INTO meta VALUES ('last_thought_id',?,?)", (tid, now))
    (cfg.thoughts_dir(rp) / f"{tid}.json").write_text(json.dumps(pkt, indent=2), "utf-8")
    return pkt

def render_thought(pkt: dict[str, Any]) -> str:
    p, kb_h = pkt["parse"], pkt["ground"].get("kb", {})
    ls = [f"=== GEMMAHARNESS THINK ({pkt['engine']} v{pkt['version']}) ===",
          f"Thought: {pkt['thought_id']} | Status: {pkt['status']}",
          f"Intent:  {p['intent']} sec={p.get('secondary_intents',[])} conf={p['confidence']:.2f} app={p['requires_approval']}",
          "Trace:   " + ", ".join(f"{t['term']}->{t['intent']}(+{t['weight']},{t['role']})" for t in p["match_trace"][:6])]
    if kb_h.get("howtos"):
        h0 = kb_h["howtos"][0]
        ls.append(f"HowTo:   {h0['howto_id']} ({h0['score']}): {h0['title']} [{h0['verify']}]")
    ls.append("Critique:")
    for c in pkt["critique"]: ls.append(f"  [{c['status']}] {c['check']}: {c['detail']}")
    if pkt["proposed_builds"]:
        ls.append("Top Gaps:")
        for b in pkt["proposed_builds"][:3]: ls.append(f"  - [{b['severity']} {b['score']}] {b['suggested_build']} ({b['gap_key']})")
    ls.append(f"Plan:    {pkt['plan']['playbook_id']} steps={pkt['plan']['steps']} auto_write=False")
    return "\n".join(ls)
