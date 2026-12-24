import io, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import ui_demos as DM

class TestG36UiDemos(unittest.TestCase):
    def test_stream_stage_box(self):
        buf = io.StringIO()
        DM._stream_stage_box(1, "Verify", "OK", 0.1, [("line1", "")], buf, width=72, animate=False)
        out = buf.getvalue()
        self.assertIn("Verify", out)
        self.assertIn("line1", out)

    def test_module_helpers(self):
        pub = [n for n in dir(DM) if not n.startswith("_") and callable(getattr(DM, n))]
        self.assertTrue(len(pub) > 0)

    def test_stream_stage_box_empty_body(self):
        buf = io.StringIO()
        DM._stream_stage_box(2, "Empty", "OK", 0.0, [], buf, width=60, animate=False)
        self.assertIn("Empty", buf.getvalue())

if __name__ == "__main__":
    unittest.main()
