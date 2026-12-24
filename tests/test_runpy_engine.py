import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import runpy_engine as RE

class TestG28RunpyEngine(unittest.TestCase):
    def test_dbracket_spans_balanced_and_unclosed(self):
        self.assertFalse(RE.has_unclosed_dbracket("$create a.py [[print(1)]]"))
        self.assertTrue(RE.has_unclosed_dbracket("$create a.py [[print(1)"))
        spans = RE.extract_dbracket_spans("[[alpha]] and [[beta]]")
        self.assertIsInstance(spans, list)
        self.assertGreaterEqual(len(spans), 2)

    def test_normalize_script_source(self):
        out = RE.normalize_script_source("x = 1\r\ny = 2\r\n")
        self.assertNotIn("\r", out)
        self.assertIn("x = 1", out)

    def test_scan_dbracket_spans(self):
        sp = RE._scan_dbracket_spans("[[ok]]")
        self.assertIsNotNone(sp)

if __name__ == "__main__":
    unittest.main()
