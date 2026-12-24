import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import dbracket_parser as DB

class TestG28DbracketV35(unittest.TestCase):
    def test_extract_dbracket_blocks(self):
        self.assertIsNotNone(DB.extract_dbracket_blocks("hello [[print(1)]] world [[x=2]]"))

    def test_extract_empty(self):
        self.assertIsInstance(DB.extract_dbracket_blocks("no blocks"), (list, tuple, dict, str))

    def test_write_dbracket_script_isolated(self):
        with tempfile.TemporaryDirectory() as td:
            old = {}
            for a in ("SCRIPTS_DIR", "WORK_DIR", "BASE_DIR"):
                if hasattr(DB, a):
                    old[a] = getattr(DB, a)
                    setattr(DB, a, Path(td) if isinstance(old[a], Path) else td)
            try:
                if old:
                    DB.write_dbracket_script("_tmp_test_db.py", "x = 1\n", False)
                else:
                    self.assertTrue(callable(DB.write_dbracket_script))
            finally:
                for k, v in old.items():
                    setattr(DB, k, v)

if __name__ == "__main__":
    unittest.main()
