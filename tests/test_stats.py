import sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import stats as ST

class TestStatsV1(unittest.TestCase):
    def test_callables_exist(self):
        self.assertTrue(callable(ST.compute_stats))
        self.assertTrue(callable(ST.summarize_harness_health))
        self.assertTrue(callable(ST.evaluate_pre_stress_readiness))

    def test_empty_db_handling(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "empty.sqlite"
            con = sqlite3.connect(str(db), timeout=5)
            con.close()
            try:
                self.assertIsNotNone(ST.compute_stats(str(db)))
            except Exception as e:
                self.assertIsInstance(e, (sqlite3.Error, KeyError, ValueError, RuntimeError))

if __name__ == "__main__":
    unittest.main()
