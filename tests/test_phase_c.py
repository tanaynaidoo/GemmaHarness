"""Phase C tests: IDF KB ranking, fan-in gap scores, KB-grounded think, fuzzy+teach, /v2."""
from __future__ import annotations
import sys, tempfile
from pathlib import Path
RP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RP / "lib"))
import knowledge_kb as kb
import nl_parser as nlp
import repl_engine_ext as rv2
import repo_graph as graph
import thinking_center as tc
import engine_config as cfg

def _sb() -> Path:
    d = Path(tempfile.mkdtemp(prefix="p4c_"))
    for s in ("bin", "lib", "tests"): (d / s).mkdir(parents=True)
    (d / "lib" / "hub_mod.py").write_text('"""Hub."""\ndef h(): return 1\n', "utf-8")
    (d / "lib" / "tiny_mod.py").write_text('def t(): return 2\n', "utf-8")
    for i in range(4):
        (d / "lib" / f"u{i}.py").write_text("import hub_mod\n", "utf-8")
    (d / "bin" / "gharness.py").write_text("# G1_GUARD_AND_EDITOR_BEGIN\n# ok\n# G1_GUARD_AND_EDITOR_END\n", "utf-8")
    return d

def run_all() -> int:
    sb = _sb(); n = 0
    r = kb.lookup_knowledge("sqlite vacuum", sb, 3)
    assert r["howtos"][0]["howto_id"] == "ht_db_maintain" and r["howtos"][0]["score"] > (r["howtos"][1]["score"] if len(r["howtos"]) > 1 else 0)
    print("PASS T1_KB_FIELD_WEIGHTED_NO_TIE"); n += 1

    graph.scan_and_index(sb)
    gs = {g["gap_key"]: g["score"] for g in graph.top_gaps(sb, 10)}
    assert gs["untested:lib/hub_mod.py"] > gs["untested:lib/tiny_mod.py"], gs
    print("PASS T2_GAP_FANIN_SCORING"); n += 1

    pkt = tc.think("maintain sqlite vacuum db", sb)
    assert pkt["plan"]["kb_howto"] == "ht_db_maintain" and tc.last_thought(sb)["thought_id"] == pkt["thought_id"]
    print("PASS T3_THINK_GROUNDS_HOWTOS_AND_MEMORY"); n += 1

    pf = nlp.parse_prompt("fix recurring impase and maintan vaccum", sb)
    roles = {t["role"] for t in pf["match_trace"]}
    assert "fuzzy" in roles and pf["intent"] in ("fix", "maintain_db"), pf
    assert nlp.teach_phrase("triage", "fix", 2.3, sb)["ok"] is True
    assert nlp.parse_prompt("triage error", sb)["intent"] == "fix"
    print("PASS T4_NLP_FUZZY_TYPO_AND_TEACH"); n += 1

    assert "ht_db_maintain" in rv2.dispatch_v2("/v2 why", sb)
    assert '"ok": true' in rv2.dispatch_v2("/v2 teach diagnose fix", sb)
    assert "ht_db_maintain" in rv2.dispatch_v2("/v2 kb sqlite vacuum", sb)
    print("PASS T5_REPL_WHY_TEACH_KB"); n += 1

    s = cfg.guard_v1_and_g1(RP)
    assert s["ok"] is True and s["v1_ok"] is True and s["g1_ok"] is True
    print(f"PASS T6_V1_SEAL_AND_G1_INTACT files={s['v1_files']} marker={s['g1_marker']}"); n += 1
    print(f"P4_PHASE_C_TESTS_ALL_PASS {n}/6"); return 0

if __name__ == "__main__":
    raise SystemExit(run_all())
