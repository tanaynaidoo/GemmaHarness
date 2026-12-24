import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import config_bridge as CB

class TestConfigBridgeV1(unittest.TestCase):
    def test_settings_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "settings.json"
            CB.save_settings({"theme": "dark", "limit": 5}, str(fp))
            got = CB.load_settings(str(fp))
            self.assertEqual(got.get("theme"), "dark")

    def test_load_missing_settings(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsInstance(CB.load_settings(str(Path(td) / "missing.json")), dict)

    def test_export_import_callables(self):
        self.assertTrue(callable(CB.export_notes_to_json))
        self.assertTrue(callable(CB.import_notes_from_json))

if __name__ == "__main__":
    unittest.main()
