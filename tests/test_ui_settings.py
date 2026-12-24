import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import ui_settings as UIS


class TestG36UiSettings(unittest.TestCase):
    def test_compose_clean_response_plain_and_debug(self):
        vals = {
            "$stageshowedus": "probe ok",
            "$groupfailedresponse": "",
            "$proposedaction": "apply fix",
            "$useracknowledge": "ready",
        }
        plain = UIS.compose_clean_response(vals, debug_mode=False)
        self.assertEqual(len(plain), 3)
        self.assertTrue(all(isinstance(r, tuple) and len(r) == 3 for r in plain))
        values = [r[2] for r in plain]
        self.assertEqual(values, ["probe ok", "apply fix", "ready"])
        self.assertNotIn("debug", [r[0] for r in plain])

        dbg = UIS.compose_clean_response(vals, debug_mode=True)
        self.assertEqual(dbg[0][0], "debug")
        self.assertIn("$stageshowedus=probe ok", dbg[0][2])
        self.assertEqual(len(dbg), 4)

    def test_compose_clean_response_empty(self):
        self.assertEqual(UIS.compose_clean_response({}, debug_mode=False), [])
        self.assertEqual(UIS.compose_clean_response({}, debug_mode=True), [])

    def test_render_clean_lines_format(self):
        vals = {"$stageshowedus": "step done", "$proposedaction": "verify"}
        lines = UIS.render_clean_lines(vals, debug_mode=False)
        self.assertIsInstance(lines, list)
        self.assertTrue(all(isinstance(x, str) for x in lines))
        joined = "\n".join(lines)
        self.assertIn("step done", joined)
        self.assertIn("verify", joined)


if __name__ == "__main__":
    unittest.main()
