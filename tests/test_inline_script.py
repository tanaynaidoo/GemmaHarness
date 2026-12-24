import base64, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import inline_script as ISV

class TestInlineScriptV1(unittest.TestCase):
    def test_sanitize_name(self):
        s = ISV._sanitize_name("my_script.py")
        self.assertIsInstance(s, str)
        self.assertTrue(s.endswith(".py") or "my_script" in s)

    def test_decode_b64_payload(self):
        enc = base64.b64encode(b"print('hi')\n").decode("ascii")
        dec = ISV.decode_b64_payload(enc)
        txt = dec[1] if isinstance(dec, tuple) else dec
        self.assertIn("print", str(txt))

    def test_write_script_atomic(self):
        with tempfile.TemporaryDirectory() as td:
            res = ISV.write_script_atomic(Path(td), "demo_inline.py", "x = 7\n")
            self.assertIsNotNone(res)
            self.assertTrue(any(p.name.endswith(".py") for p in Path(td).iterdir()))

if __name__ == "__main__":
    unittest.main()
