import json, pathlib, sys, tempfile, unittest
LIB = pathlib.Path(__file__).resolve().parent.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import planner as PL
import reports as RP
import skill_registry as REG
import skill_store as SS

class TestP4Planner(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._td.name)
        (self.root / "config").mkdir(parents=True)
        (self.root / "config" / "core_manifest.json").write_text(
            json.dumps({"files": {"lib/sealed_v1.py": "abc123"}}), "utf-8"
        )
        SS.ensure_bank("orchestration_dags", domain="orchestration", tags="dag", root=self.root)
        SS.upsert_entries("orchestration_dags", [
            {"id": "dag_refactor", "title": "Refactor DAG", "category": "cycle_dag", "tags": "dag,refactor", "body": "Stages: baseline -> refactor -> verify. Query: safety_policies.", "verify_hint": "suites rc=0"},
            {"id": "dag_audit", "title": "Audit DAG", "category": "cycle_dag", "tags": "dag,audit", "body": "Stages: inspect -> report.", "verify_hint": "qc=ok"},
            {"id": "dag_perf", "title": "Perf DAG", "category": "cycle_dag", "tags": "dag,perf", "body": "Stages: measure -> tune.", "verify_hint": "delta logged"},
            {"id": "dag_schema", "title": "Schema DAG", "category": "cycle_dag", "tags": "dag,schema", "body": "Stages: snapshot -> migrate.", "verify_hint": "rows intact"},
        ], root=self.root)
        REG.register_db("orchestration_dags", "state/p4/skills/orchestration_dags.sqlite", "orchestration", "dags", ["fts5"], ["dag"], fts=("entries_fts","entries","id","title","body"), root=self.root)
        SS.ensure_bank("safety_policies", domain="safety", tags="safety,policy", root=self.root)
        SS.upsert_entries("safety_policies", [
            {"id": "pol_backup", "title": "Backup Before Edit", "category": "policy", "tags": "safety,policy,backup", "body": "Always keep a backup before modifying code.", "verify_hint": "bak exists"},
            {"id": "pol_ro", "title": "Readonly Scans", "category": "policy", "tags": "safety,policy,readonly", "body": "Open audits in readonly mode.", "verify_hint": "mode=ro"},
            {"id": "pol_ram", "title": "RAM Floor", "category": "policy", "tags": "safety,policy,ram", "body": "Respect memory floor during scans.", "verify_hint": "mem>=250MB"},
            {"id": "pol_gate", "title": "Approval Gate", "category": "policy", "tags": "safety,policy,approval", "body": "Require human approval for writes.", "verify_hint": "approved"},
        ], root=self.root)
        REG.register_db("safety_policies", "state/p4/skills/safety_policies.sqlite", "safety", "policies", ["fts5"], ["safety", "policy"], fts=("entries_fts","entries","id","title","body"), root=self.root)

    def tearDown(self):
        self._td.cleanup()

    def test_grounded_plan_and_report(self):
        p = PL.plan_goal("refactor backup baseline", target_files=["lib/memory.py"], persist=True, source_cycle="t1", root=self.root)
        self.assertFalse(p["impasse"])
        self.assertEqual(p["dag"]["id"], "dag_refactor")
        self.assertTrue(len(p["gates"]) >= 1)
        got = RP.get_report(p["report"]["report_id"], root=self.root)
        self.assertEqual(got["kind"], "plan")

    def test_honest_impasse_unknown_goal(self):
        p = PL.plan_goal("zzznomatch999", persist=True, source_cycle="t2", root=self.root)
        self.assertTrue(p["impasse"])
        self.assertEqual(p["reason"], "no_matching_dag")
        got = RP.get_report(p["report"]["report_id"], root=self.root)
        self.assertEqual(got["kind"], "impasse")

    def test_frozen_boundary_blocks_plan(self):
        p = PL.plan_goal("refactor baseline", target_files=["lib/sealed_v1.py"], persist=True, source_cycle="t3", root=self.root)
        self.assertTrue(p["impasse"])
        self.assertEqual(p["reason"], "frozen_target_blocked")
        self.assertEqual(p["blocked_targets"], ["lib/sealed_v1.py"])

if __name__ == "__main__":
    unittest.main()
