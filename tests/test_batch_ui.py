"""Tests for Cycle v1 Batch UI, Impasse Report, Confidence, Preview, History & Frozen G1."""
import json, sys, tempfile
from pathlib import Path

RP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RP / "lib"))

import batch_impasse as imp
import batch_presets as pre
import batch_render as rnd
import cycle_batch_ui as ui
import cycle_spec as cs

def _repo(td: Path) -> Path:
    for sub in ("bin", "lib", "tests", "config", "state"):
        (td / sub).mkdir(parents=True, exist_ok=True)
    (td / "bin" / "gharness.py").write_text(
        "# G1_GUARD_AND_EDITOR_BEGIN\ndef guarded(): return 1\n# G1_GUARD_AND_EDITOR_END\n",
        encoding="utf-8",
    )
    return td

# T1: Rounded Unicode box rendering + mutating diff preview
card = rnd.render_plan_card({"index": 1, "id": "t", "title": "Test Plan", "stages": [
    {"id": "1.1", "action": "patch_anchor", "label": "p", "target": "lib/a.py", "old": "x\ny", "new": "z", "mutating": True},
]}, 2)
assert "\u256d" in card and "\u256f" in card and "preview: lib/a.py (patch -2/+1L)" in card
print("T1_RENDER_PREVIEW PASS")

# T2: ast_repair auto syntax_err extraction on pre-existing broken file in temp repo
with tempfile.TemporaryDirectory() as s:
    td = _repo(Path(s))
    (td / "lib" / "_b21_broken.py").write_text("def ok(x)\n    return x + 1\n", encoding="utf-8")
    rep = cs.execute_cycle_spec(td, {"goal": "auto syntax_err", "steps": [
        {"action": "ast_repair", "target": "lib/_b21_broken.py"},
        {"action": "run_python", "target": "lib/_b21_broken.py"},
    ]}, sandbox_first=True, apply=False)
    assert (rep.get("overall_verdict") or rep.get("verdict")) == "PASS", rep
    print("T2_AST_REPAIR_AUTO PASS")

# T3: Interactive gate flow + timestamped archive + Cycle v1 schema/version
with tempfile.TemporaryDirectory() as s:
    td = _repo(Path(s))
    j = json.dumps({"debug": True, "groups": [
        {"id": "g_mut", "title": "Mixed", "stages": [
            {"action": "ast_check", "label": "ast_check"},
            {"action": "write_file", "label": "write_tmp", "target": "lib/_x.py", "content": "X=1\n"},
        ]},
        {"id": "g_chk", "title": "Verify", "stages": [{"action": "g1_guard_check", "label": "g1_check"}]},
    ]})
    o0, pg0 = ui.handle_cycle_batch_command(f"/cycle batch {j}", root=td)
    assert "preview: write_file -> lib/_x.py" in o0
    o1, pg1 = ui.handle_cycle_batch_command("2 read-only", root=td, pending_gate=pg0)
    assert "[SKIP]" in o1
    o2, pg2 = ui.handle_cycle_batch_command("1", root=td, pending_gate=pg1)
    assert pg2 and "[DEBUG VARS]" in o2 and not (td / "lib" / "_x.py").exists()
    o3, pg3 = ui.handle_cycle_batch_command("1", root=td, pending_gate=pg2)
    assert pg3 is None and "FINAL RUN REPORT (Cycles 1-2 Complete)" in o3 and "Overall: PASS" in o3
    rp_j = json.loads((td / "state" / "reports" / "latest_cycle_batch.json").read_text("utf-8"))
    assert rp_j.get("schema") == "cycle_v1_batch_report" and rp_j.get("version") == imp.CYCLE_V1_VERSION
    assert len(list((td / "state" / "reports" / "batches").glob("cb_*.json"))) == 1
    print("T3_GATE_ARCHIVE_V1 PASS")

# T4: Frozen G1 BLOCKED drops confidence to 0.00 & writes rich IMPASSE REPORT
with tempfile.TemporaryDirectory() as s:
    td = _repo(Path(s))
    j = json.dumps({"auto_approve": True, "groups": [{"id": "g_bad", "title": "Try G1", "stages": [
        {"action": "patch_anchor", "label": "bad_g1", "target": "bin/gharness.py", "old": "return 1", "new": "return 2"},
    ]}]})
    out, pg = ui.handle_cycle_batch_command(f"/cycle batch {j}", root=td)
    assert pg is None and "IMPASSE REPORT" in out and "frozen_g1_block" in out and "1.00->0.00" in out
    assert (td / "state" / "reports" / "latest_impasse.json").is_file()
    print("T4_G1_IMPASSE_0CONF PASS")

# T5: Deterministic failure drops confidence & emits rich Impasse Report
with tempfile.TemporaryDirectory() as s:
    td = _repo(Path(s))
    j = json.dumps({"auto_approve": True, "groups": [{"id": "g_fail", "title": "Bad", "stages": [
        {"action": "bogus_stage", "label": "nope"},
    ]}]})
    out, pg = ui.handle_cycle_batch_command(f"/cycle batch {j}", root=td)
    assert pg is None and "IMPASSE REPORT" in out and "What Was Tried:" in out and "Proposed Recovery Plan" in out and "Question:" in out
    print("T5_CONF_DROP_IMPASSE PASS")

# T6: Default audit preset is split into 3 fast groups
gs, _ = pre.build_preset_groups("audit")
assert [g["id"] for g in gs] == ["audit_core", "audit_suite", "audit_chain"], [g["id"] for g in gs]
print("T6_AUDIT_3GROUPS PASS")

print("BATCH_UI_TESTS_ALL_PASS 6/6")
