import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import cycle_reports as CR
class TestP3CycleReports(unittest.TestCase):
    def test_helpers(self):
        self.assertIn("T", CR._now_iso())
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNotNone(CR._reports_dir(Path(td)))
        self.assertIsInstance(CR._scan_metrics({"files": [], "syntax_errors": []}), dict)
        self.assertIsInstance(CR.evaluate_criteria([], {"files": []}, {"files": []}, []), list)
        self.assertTrue(callable(CR.build_cycle_report))
if __name__ == "__main__": unittest.main()
