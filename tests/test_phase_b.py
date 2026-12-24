"""Phase B tests for GemmaHarness v2 KB, NLP v1.1, Gap Governance & /v2 REPL."""
from __future__ import annotations
import sys, tempfile
from pathlib import Path

RP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RP / "lib"))
import brain_db as db
import gap_analyzer as ga
import knowledge_kb as kb
import nl_parser as nlp
import repl_engine_ext as rv2
import repo_graph as graph
import engine_config as cfg

def _sb() -> Path:
    d = Path(tempfile.mkdtemp(prefix="p4b_"))
    for s in ("bin", "lib", "tests"): (d / s).mkdir(parents=True)
    (d / "lib" / "demo_mod.py").write_text('"""Demo."""\ndef f(): return 1\n', "utf-8")
    (d / "bin" / "gharness.py").write_text("# G1_GUARD_AND_EDITOR_BEGIN\n# ok\n# G1_GUARD_AND_EDITOR_END\n", "utf-8")
    return d

def run_all() -> int:
    sb = _sb(); n = 0
    ks = kb.init_kb(sb)
    assert ks["subjects"] == 8 and ks["topics"] == 20 and ks["howtos"] == 14
    print("PASS T1_KB_SEED_COUNTS"); n += 1

    lk = kb.lookup_knowledge("sqlite vacuum integrity", sb, 3)
    assert lk["howtos"] and lk["howtos"][0]["howto_id"] == "ht_db_maintain"
    print("PASS T2_KB_LOOKUP_AND_TRACE"); n += 1

    p1 = nlp.parse_prompt("list playbooks", sb)
    pb_hits = [t for t in p1["match_trace"] if t["matched"].startswith("playbook")]
    assert len(pb_hits) == 1, f"double score: {pb_hits}"
    print("PASS T3_NLP_DEDUPE_NO_DOUBLE_SCORE"); n += 1

    p2 = nlp.parse_prompt("audit gaps and propose playbooks don't touch g1", sb)
    assert p2["intent"] == "gap_audit" and "propose" in p2["secondary_intents"]
    assert "forbid_g1" in p2["constraints"] and p2["negations"] and p2["ambiguous"] is False
    print("PASS T4_NLP_NEGATION_AND_MULTI_INTENT"); n += 1

    graph.scan_and_index(sb)
    rm0 = ga.build_roadmap(sb)
    gk = rm0["clusters"][0]["samples"][0]
    assert ga.set_gap_status(gk, "approved", sb)["ok"] is True
    assert ga.build_roadmap(sb)["status_counts"]["approved"] == 1
    print("PASS T5_GAP_CLUSTER_AND_GOVERNANCE"); n += 1

    assert "ht_db_maintain" in rv2.dispatch_v2("/v2 kb sqlite vacuum", sb)
    assert "KB_STATS" in rv2.dispatch_v2("/v2 subjects", sb)
    assert "ROADMAP" in rv2.dispatch_v2("/v2 roadmap", sb)
    assert "GEMMAHARNESS V2" in rv2.dispatch_v2("/v2 help", sb)
    print("PASS T6_REPL_V2_COMMANDS"); n += 1

    s = cfg.guard_v1_and_g1(RP)
    assert s["ok"] is True and s["v1_ok"] is True and s["g1_ok"] is True
    print(f"PASS T7_V1_SEAL_AND_G1_INTACT files={s['v1_files']} marker={s['g1_marker']}"); n += 1

    print(f"P4_PHASE_B_TESTS_ALL_PASS {n}/7")
    return 0

if __name__ == "__main__":
    raise SystemExit(run_all())
