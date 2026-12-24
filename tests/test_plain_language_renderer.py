import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import plain_language_renderer as PLR

class TestPlainLanguageRenderer(unittest.TestCase):
    def test_registry_non_empty(self):
        self.assertTrue(bool(PLR.state_var_registry()))

    def test_translate_validate_render(self):
        reg = PLR.state_var_registry()
        sample = {k: 1 for k in list(reg.keys())[:3]} if isinstance(reg, dict) else {}
        self.assertIsNotNone(PLR.translate_state_fields(sample))
        self.assertIsNotNone(PLR.validate_state_against_registry(sample))
        self.assertIsNotNone(PLR.render_state_plain_language(sample, False))

    def test_save_state_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "snap.json"
            PLR.save_state_snapshot({"ok": True}, str(out))
            self.assertTrue(out.exists())

if __name__ == "__main__":
    unittest.main()
