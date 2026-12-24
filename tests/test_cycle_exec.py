import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import cycle_exec as CE

class TestP4CycleExec(unittest.TestCase):
    def test_cycles_dir_and_plan(self):
        with tempfile.TemporaryDirectory() as td:
            d = CE.cycles_dir(Path(td))
            self.assertIsNotNone(d)
            self.assertIsNotNone(CE.plan_cycle("verify", [], Path(td)))
            self.assertTrue(callable(CE.save_run))

if __name__ == "__main__": unittest.main()
