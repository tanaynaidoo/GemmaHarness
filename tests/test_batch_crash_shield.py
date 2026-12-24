import sqlite3, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import batch_crash_shield as BCS

class TestP1BatchCrashShield(unittest.TestCase):
    def test_env_and_schema(self):
        self.assertIsInstance(BCS._now(), str)
        env = BCS.build_clean_subprocess_env(ROOT, offline=True)
        self.assertIsInstance(env, dict)
        con = sqlite3.connect(":memory:")
        BCS.ensure_guard_schema(con)
        con.close()

if __name__ == "__main__":
    unittest.main()
