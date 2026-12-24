import sqlite3, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import specialist_engine as SE
class TestP1SpecialistEngine(unittest.TestCase):
    def test_schema_seed_recommend(self):
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "spec.sqlite")
            con = sqlite3.connect(str(SE._db(db)), timeout=5)
            try:
                SE.ensure_specialist_schema(con); con.commit()
            finally:
                con.close()
            self.assertIsNotNone(SE.seed_default_rules(db))
            self.assertIsNotNone(SE.recommend_strategy("syntax_error", "code", db))
            self.assertTrue(len(SE._now()) >= 10)
if __name__ == "__main__": unittest.main()
