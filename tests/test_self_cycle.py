import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import self_cycle as SC

class TestSelfCycleV1(unittest.TestCase):
    def test_default_stage_script(self):
        src = SC._default_stage_script(1, "probe")
        self.assertIsInstance(src, str)
        self.assertGreater(len(src), 0)

    def test_evaluate_last_cycle_missing_or_sample(self):
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "last.log"
            lp.write_text("EXIT rc=0\nOK\n", encoding="utf-8")
            ev = SC.evaluate_last_cycle(lp)
            self.assertIsInstance(ev, dict)

    def test_propose_next_group_plan_offline(self):
        plan = SC.propose_next_group_plan("audit stability", allow_live_api=False)
        self.assertIsInstance(plan, dict)

if __name__ == "__main__":
    unittest.main()
