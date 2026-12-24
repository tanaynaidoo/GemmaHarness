import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import harness_runner as HR

class TestHarnessRunner(unittest.TestCase):
    def test_extract_cycle_summary(self):
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "cycle.log"
            lp.write_text("EXIT rc=0\nOK\n", encoding="utf-8")
            s = HR.extract_cycle_summary(lp)
            self.assertIsNotNone(s)

if __name__ == "__main__":
    unittest.main()
