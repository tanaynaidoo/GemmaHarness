"""End-to-end foundation tests for GemmaHarness v2 (SQLite LLM + Cycle v2)."""
from __future__ import annotations
import sys, tempfile
from pathlib import Path

RP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RP / "lib"))
import brain_db as db
import cycle_runtime as cyc
import nl_parser as nlp
import repo_graph as graph
import thinking_center as tc
import engine_config as cfg

def _mk_sandbox() -> Path:
    d = Path(tempfile.mkdtemp(prefix="p4t_"))
    (d / "lib").mkdir(parents=True)
    (d / "tests").mkdir(parents=True)
    (d / "bin").mkdir(parents=True)
    (d / "lib" / "sample_mod.py").write_text('"""Sample."""\ndef hello():\n    return 1\n', "utf-8")
    (d / "bin" / "gharness.py").write_text("# G1_GUARD_AND_EDITOR_BEGIN\n# ok\n# G1_GUARD_AND_EDITOR_END\n", "utf-8")
    return d

def run_all() -> int:
    ok = 0
    # T1: DB schema & seed
    sb = _mk_sandbox()
    st = db.init_db(sb)
    assert st["integrity"] == "ok" and st["counts"]["playbooks"] >= 9 and st["counts"]["lexicon"] >= 40
    print("PASS T1_DB_SCHEMA_AND_SEED"); ok += 1

    # T2: AST repo graph & gap detection
    g = graph.scan_and_index(sb)
    assert g["files"] >= 2 and g["symbols"] >= 1 and g["gaps_detected"] >= 1
    print("PASS T2_REPO_GRAPH_AND_GAPS"); ok += 1

    # T3: NL parser intent + slots + SQLite trace
    p = nlp.parse_prompt("audit gaps in lib/sample_mod.py offline without touching g1", root=sb)
    assert p["intent"] == "gap_audit" and p["confidence"] >= 0.65 and "forbid_g1" in p["constraints"]
    assert "lib/sample_mod.py" in p["target_files"] and len(p["match_trace"]) >= 2
    print("PASS T3_NL_PARSER_INTENT_SLOTS_TRACE"); ok += 1

    # T4: Ambiguity & clarifying questions
    pa = nlp.parse_prompt("xyzzy blorp quux", root=sb)
    assert pa["ambiguous"] is True and len(pa["clarifying_questions"]) >= 1 and pa["confidence"] < 0.40
    print("PASS T4_NL_PARSER_AMBIGUITY_QUESTIONS"); ok += 1

    # T5: 6-stage thinking center + never autonomous write
    pkt = tc.think("build a new module to track errors", root=sb)
    assert pkt["engine"] == cfg.ENGINE_ID and pkt["plan"]["autonomous_write_allowed"] is False
    assert pkt["plan"]["requires_human_approval"] is True and len(pkt["critique"]) >= 4
    print("PASS T5_THINKING_CENTER_6STAGES_APPROVAL_GATE"); ok += 1

    # T6: Impasse memory & recurrence escalates into capability_gaps
    r1 = __import__("feedback_loop").record_impasse("sig_patch_anchor", "patch_anchor", "NO_MATCH", "foo.py", "miss1", "pb_fix_impasse", 0.65, "Add AST patch fallback", sb)
    r2 = __import__("feedback_loop").record_impasse("sig_patch_anchor", "patch_anchor", "NO_MATCH", "foo.py", "miss2", "pb_fix_impasse", 0.30, "Add AST patch fallback", sb)
    assert r1["recurrence_count"] == 1 and r2["recurrence_count"] == 2 and r2["escalated_gap"] is True
    print("PASS T6_IMPASSE_MEMORY_AND_RECURRENCE_GAP"); ok += 1

    # T7: Physical DB maintenance & transparent feedback weight update
    m = db.maintain_db(sb)
    fb = db.record_feedback("pb_gap_full", "pass", "verified", sb)
    assert m["integrity_ok"] is True and fb["ok"] is True and fb["runs_ok"] == 1
    print("PASS T7_DB_MAINTENANCE_AND_FEEDBACK_WEIGHTS"); ok += 1

    # T8: Real repo Frozen G1 & Cycle v1 seal intact!
    seal = cfg.guard_v1_and_g1(RP)
    assert seal["ok"] is True and seal["v1_ok"] is True and seal["g1_ok"] is True, f"SEAL FAIL: {seal}"
    print(f"PASS T8_V1_SEAL_AND_G1_INTACT files={seal['v1_files']} marker={seal['g1_marker']}")
    ok += 1

    print(f"P4_FOUNDATION_TESTS_ALL_PASS {ok}/8")
    return 0

if __name__ == "__main__":
    raise SystemExit(run_all())
