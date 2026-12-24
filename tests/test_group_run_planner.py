import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import group_run_planner as GRP

class TestGroupRunPlanner(unittest.TestCase):
    def test_parse_and_propose(self):
        parsed = GRP.parse_group_run_output("EXIT rc=0\nOK\n")
        self.assertIsInstance(parsed, dict)
        prop = GRP.propose_next_group_run(2, parsed, {"ok": True})
        self.assertIsInstance(prop, dict)

    def test_renumber_stages(self):
        plan = {"stages": [{"id": 9, "name": "a"}, {"id": 42, "name": "b"}]}
        out = GRP._renumber_stages(plan)
        self.assertIsInstance(out, dict)

    def test_planner_class_present(self):
        self.assertTrue(callable(GRP.InteractiveGroupPlanner))

if __name__ == "__main__":
    unittest.main()
