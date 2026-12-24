import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import io_parser as IP

class TestIoParser(unittest.TestCase):
    def test_strip_ansi_and_sanitize(self):
        raw = "\x1b[32mhello\x1b[0m   world\n"
        self.assertEqual(IP.strip_ansi(raw).strip(), "hello   world")
        s = IP.sanitize_prompt(raw)
        self.assertIsInstance(s, str)
        self.assertIn("hello", s)

    def test_collapse_and_compact(self):
        c = IP.collapse_repeated_phrases("check status check status now")
        self.assertIsInstance(c, str)
        cp = IP.compact_prompt_text("  a   b\n\n\nc  ")
        self.assertIsInstance(cp, str)
        self.assertIn("a", cp)

    def test_estimate_tokens(self):
        self.assertGreater(IP.estimate_tokens("hello world this is a token test"), 0)
        self.assertEqual(IP.estimate_tokens(""), 0)

if __name__ == "__main__":
    unittest.main()
