import sqlite3, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import cycle_sandbox as CS

class TestP1CycleSandbox(unittest.TestCase):
    def test_helpers_and_schema(self):
        self.assertIsInstance(CS._now(), str)
        self.assertIsInstance(CS._sub_env(), dict)
        con = sqlite3.connect(":memory:")
        try:
            CS.ensure_cycle_schema(con)
            tbls = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            self.assertTrue(len(tbls) > 0)
        finally:
            con.close()

    def test_auto_refract_source(self):
        self.assertIsNotNone(CS.auto_refract_source("x = 1\n"))

if __name__ == "__main__": unittest.main()
