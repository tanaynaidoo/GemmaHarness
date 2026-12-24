import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import cycle_report_project as G25
class TestG25CycleReportProject(unittest.TestCase):
    def test_json_and_suggest(self):
        with tempfile.TemporaryDirectory() as td:
            fp = str(Path(td) / "x.json")
            G25._save_json(fp, {"k": 1})
            self.assertEqual(G25._load_json(fp, {}), {"k": 1})
            self.assertEqual(G25._load_json(str(Path(td) / "m.json"), {"d": 2}), {"d": 2})
        self.assertIsNotNone(G25.suggest_next_run({}, {}, {}, {}))
if __name__ == "__main__": unittest.main()
