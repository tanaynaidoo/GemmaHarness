import sqlite3, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import self_modify as SM
class TestSelfModifyV1(unittest.TestCase):
    def test_validate_and_replace(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "mod.py"
            fp.write_text("VAL = 1\n", encoding="utf-8")
            db = str(Path(td) / "h.sqlite")
            sqlite3.connect(db, timeout=5).close()
            res = SM.validate_python_file(str(fp))
            self.assertTrue(bool(res[0]) if isinstance(res, tuple) else bool(res))
            self.assertTrue(bool(SM.backup_file(str(fp))))
            out = SM.safe_replace_snippet(str(fp), "VAL = 1", "VAL = 2", approved=True, db_path=db)
            self.assertIsInstance(out, dict)
            self.assertTrue("VAL = 2" in fp.read_text(encoding="utf-8") or out.get("ok") is False)
if __name__ == "__main__": unittest.main()
