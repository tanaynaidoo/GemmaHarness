"""GemmaHarness v2 /v2 REPL router (hooked directly inside gemini>)."""
from __future__ import annotations
import json
from pathlib import Path
import brain_db as db
import cycle_runtime as cyc
import gap_analyzer as ga
import knowledge_kb as kb
import nl_parser as nlp
import repo_graph as graph
import thinking_center as tc
import engine_config as cfg

HELP = (
    "=== GEMMAHARNESS V2 (/v2) ===\n"
    "  /v2 think <text>      - 6-stage KB-grounded thinking\n"
    "  /v2 why               - Explain last thought trace & KB grounding\n"
    "  /v2 parse <text>      - Local SQLite LLM parse (fuzzy+dedupe+negation)\n"
    "  /v2 teach <term> <intent> - Grow SQLite lexicon vocabulary\n"
    "  /v2 kb <query>        - Weighted IDF search of subjects/topics/howtos\n"
    "  /v2 subjects          - Knowledge base counts & subjects\n"
    "  /v2 roadmap           - Fan-in impact-weighted gap roadmap\n"
    "  /v2 gaps              - Scan & list top ranked gaps\n"
    "  /v2 approve|dismiss <gap_key> | /v2 feedback <pb> <pass|fail>\n"
    "  /v2 impasses | playbooks | sys | db status|maintain | seal | cycle audit"
)

def dispatch_v2(raw: str, root: Path | None = None) -> str:
    rp = cfg.repo_root(root); db.init_db(rp); kb.init_kb(rp)
    s = str(raw or "").strip()
    if s.startswith("/v2"): s = s[3:].strip()
    if not s or s in ("help", "?"): return HELP
    parts = s.split(); cmd, rest = parts[0].lower(), " ".join(parts[1:]).strip()
    if cmd == "think": return tc.render_thought(tc.think(rest or "status", root=rp))
    if cmd == "why":
        lt = tc.last_thought(rp)
        return "NO_LAST_THOUGHT" if not lt else tc.render_thought(lt)
    if cmd == "parse":
        p = nlp.parse_prompt(rest or "status", root=rp)
        return f"INTENT={p['intent']} SEC={p['secondary_intents']} CONF={p['confidence']:.2f} NEG={p['negations']} TRACE={[(t['term'],t['matched'],t['role']) for t in p['match_trace'][:5]]}"
    if cmd == "teach" and len(parts) >= 3:
        return json.dumps(nlp.teach_phrase(parts[1], parts[2], 2.2, rp))
    if cmd in ("kb", "howto"):
        r = kb.lookup_knowledge(rest or "sqlite", root=rp, limit=3)
        ls = [f"KB_V{r['kb_version']} ({r['engine']}) q='{r['query']}'"]
        for h in r["howtos"]: ls.append(f"  HOWTO {h['howto_id']} ({h['score']}): {h['title']} {h['hits'][:3]}")
        for t in r["topics"]: ls.append(f"  TOPIC {t['topic_id']} ({t['score']}): {t['title']} | gotcha={t['gotchas'][0] if t['gotchas'] else ''}")
        return "\n".join(ls)
    if cmd == "subjects":
        st = kb.kb_stats(rp)
        with db.connect(rp) as con: rows = con.execute("SELECT subject_id,title,priority FROM subjects ORDER BY priority DESC").fetchall()
        return f"KB_STATS {st}\n" + "\n".join(f"  - {r[0]} (p={r[2]}): {r[1]}" for r in rows)
    if cmd == "roadmap":
        rm = ga.build_roadmap(rp, limit=6)
        return f"ROADMAP clusters={rm['total_clusters']} counts={rm['status_counts']}\n" + "\n".join(
            f"  - {c['subsystem']}: {c['count']} gaps (max={c['max_score']}) {c['categories']}" for c in rm["clusters"])
    if cmd == "gaps":
        st = graph.scan_and_index(rp); gs = graph.top_gaps(rp, 6)
        return f"GAPS files={st['files']} syms={st['symbols']}\n" + "\n".join(f"  - [{g['severity']} {g['score']}] {g['gap_key']}" for g in gs)
    if cmd == "sys":
        return json.dumps({"engine": cfg.ENGINE_ID, "version": cfg.VERSION, "db": db.db_stats(rp)["counts"], "kb": kb.kb_stats(rp), "seal": cfg.guard_v1_and_g1(rp)})
    if cmd in ("approve", "dismiss"): return json.dumps(ga.set_gap_status(rest, "approved" if cmd == "approve" else "dismissed", rp))
    if cmd == "feedback" and len(parts) >= 3: return json.dumps(db.record_feedback(parts[1], parts[2], " ".join(parts[3:]), rp))
    if cmd == "impasses":
        with db.connect(rp) as con: rows = con.execute("SELECT signature,recurrence_count,proposed_system FROM impasse_log ORDER BY recurrence_count DESC LIMIT 6").fetchall()
        return f"IMPASSES={len(rows)}\n" + "\n".join(f"  - {r[0]} ({r[1]}x) -> {r[2]}" for r in rows)
    if cmd == "playbooks":
        with db.connect(rp) as con: rows = con.execute("SELECT playbook_id,intent,prior_conf,requires_approval FROM playbooks ORDER BY intent").fetchall()
        return f"PLAYBOOKS={len(rows)}\n" + "\n".join(f"  - {r[0]} [{r[1]}] conf={r[2]:.2f} app={bool(r[3])}" for r in rows)
    if cmd == "seal": return json.dumps(cfg.guard_v1_and_g1(rp))
    if cmd == "db":
        res = db.maintain_db(rp) if rest == "maintain" else db.db_stats(rp)
        return f"DB integrity={res['integrity']} bytes={res['bytes']} counts={res['counts']}"
    if cmd == "cycle":
        if rest.startswith("plan"): return tc.render_thought(tc.think(rest[4:].strip() or "plan next step", root=rp))
        res = cyc.run_audit_cycle("repl audit", root=rp)
        return f"CYCLE_V2 {res['run_id']} status={res['status']} conf={res['confidence']:.2f}"
    return HELP
