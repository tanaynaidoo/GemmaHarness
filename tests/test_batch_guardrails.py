import base64, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import batch_guardrails as BG

class TestP1BatchGuardrails(unittest.TestCase):
    def test_check_text_clean_and_strip_paste(self):
        self.assertIsNone(BG.check_text_clean("def x():\n    return 1\n", "ok"))
        cleaned = BG.strip_bracketed_paste("\x1b[200~hello\x1b[201~")
        self.assertIn("hello", cleaned)

    def test_decode_b64_strict_and_verify(self):
        b64 = base64.b64encode(b"x = 1\n").decode("ascii")
        dec = BG.decode_b64_strict(b64, "t")
        self.assertIsNotNone(dec)
        res = BG.verify_py_source_strict("def f():\n    return 2\n", "ok.py")
        self.assertTrue(bool(res[0] if isinstance(res, tuple) else res))

    def test_atomic_write_py(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "m.py"
            BG.atomic_write_py(p, "def g():\n    return 3\n", Path(td) / "bak")
            self.assertIn("return 3", p.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
