import sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import session_resume as SR

class TestSessionResumeV1(unittest.TestCase):
    def test_checkpoint_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "sr.sqlite"
            con = sqlite3.connect(str(dbp))
            SR.ensure_checkpoint_schema(con)
            con.close()
            SR.save_exit_checkpoint("s1", "v2 audit", db_path=dbp)
            last = SR.resume_last_session(db_path=dbp)
            self.assertIsNotNone(last)
            rows = SR.list_session_checkpoints(limit=5, db_path=dbp)
            self.assertGreaterEqual(len(rows), 1)

if __name__ == "__main__":
    unittest.main()
