import sqlite3, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import nl_code_parser as NLP

class TestP1NlCodeParser(unittest.TestCase):
    def test_helpers_and_schema(self):
        self.assertIsInstance(NLP._now(), str)
        toks = NLP._tok("Find def foo in bar.py")
        self.assertGreater(toks if isinstance(toks, int) else len(toks), 0)
        con = sqlite3.connect(":memory:")
        try:
            NLP.ensure_trace_schema(con)
            self.assertIsInstance(NLP._has_tbl(con, "nope"), bool)
        finally:
            con.close()

    def test_nl_to_directive_no_trace(self):
        self.assertIsInstance(NLP.nl_to_directive("Find def foo in bar.py", log_trace=False), dict)

if __name__ == "__main__":
    unittest.main()
