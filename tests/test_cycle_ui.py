"""Strict colour, raw-width, zero-leak & choice-gate tests for Cycle V2 UI."""
import pathlib, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import ui_boxes as bx
import cycle_engine_ui as ui


class TestCycleV2UI(unittest.TestCase):
    def _all_modes(self):
        return [
            ("auto", ui.render_autonomous(ui.mock_groups(False), "state/reports/r.txt", "rid_123")),
            ("fail", ui.render_autonomous(ui.mock_groups(True), "state/reports/r.txt", "rid_err")),
            ("choice", ui.render_choice_single()),
        ]

    def test_01_frozen_palette_and_no_leak(self):
        for name, lines in self._all_modes():
            res = bx.validate_palette(lines)
            self.assertEqual(res["bad_codes"], [], f"{name}: bad ANSI {res['bad_codes']}")
            self.assertEqual(res["unclosed"], [], f"{name}: unclosed {res['unclosed']}")

    def test_02_raw_width_cap_60(self):
        for name, lines in self._all_modes():
            res = bx.validate_palette(lines)
            self.assertEqual(res["over"], [], f"{name}: over 60 raw {res['over']}")

    def test_03_colons_are_dark_grey(self):
        for name, lines in self._all_modes():
            for tag in ("Actions", "Risk", "Expected", "Pre Run Thoughts",
                        "My Thoughts Are", "Open items", "Suggestions for the next Group"):
                hits = [ln for ln in lines if (bx.PAL["GY"] + ":" in ln or bx.PAL["GY"] + tag + ":" in ln) and tag in bx.strip_ansi(ln)]
                if any(tag in bx.strip_ansi(ln) for ln in lines):
                    self.assertTrue(hits, f"{name}: '{tag}' colon not GY")

    def test_04_auto_complete_no_fake_choice(self):
        lines = ui.render_autonomous(ui.mock_groups(False), "state/reports/r.txt", "rid_ok")
        txt = "\n".join(bx.strip_ansi(x) for x in lines)
        self.assertNotIn("[choice]", txt)
        self.assertNotIn("Approve?", txt)
        self.assertIn("FINAL REPORT |complete|", txt)
        self.assertIn("Advised — proceeding.", txt)
        self.assertIn("My Thoughts Are:", txt)
        self.assertIn("Open items:", txt)
        self.assertIn("Suggestions for the next Group:", txt)

    def test_05_fail_shows_choice_and_red(self):
        lines = ui.render_autonomous(ui.mock_groups(True), "state/reports/r.txt", "rid_fail")
        joined = "\n".join(lines)
        txt = bx.strip_ansi(joined)
        self.assertIn("[choice]", txt)
        self.assertIn("|failed|", txt)
        self.assertIn(bx.PAL["RE"] + "|failed|", joined)
        self.assertIn("override blocked", txt)

    def test_06_choice_single_has_approve_box(self):
        lines = ui.render_choice_single()
        txt = "\n".join(bx.strip_ansi(x) for x in lines)
        self.assertIn("Approve? 1=yes, 2=make changes", txt)
        self.assertIn("[choice]", txt)
        self.assertIn("Risk for batch:", txt)
        self.assertIn("⚠", txt)

    def test_07_extract_rid_from_dict(self):
        self.assertEqual(ui.extract_rid({"report_id": "abc_123", "sha12": "fff"}), "abc_123")
        self.assertEqual(ui.extract_rid("plain_id"), "plain_id")
        self.assertEqual(ui.extract_rid(None), "unknown")

    def test_08_plain_and_ascii_zero_ansi(self):
        for fn in (lambda: ui.render_autonomous(ui.mock_groups(False), plain=True),
                   lambda: ui.render_choice_single(plain=True)):
            joined = "\n".join(fn())
            self.assertNotIn("\033[", joined)
        asc = "\n".join(bx.strip_ansi(x) for x in ui.render_choice_single(ascii_only=True))
        self.assertNotIn("═", asc)
        self.assertNotIn("⚠", asc)


if __name__ == "__main__":
    unittest.main()
