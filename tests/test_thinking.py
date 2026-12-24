"""Isolated tests for pure rendering helpers in lib/thinking_ui.py."""
from __future__ import annotations
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import thinking_ui as thk


class TestG36Thinking(unittest.TestCase):
    def test_strip_ansi_and_visible_len(self) -> None:
        s = "\x1b[32mhello\x1b[0m"
        self.assertEqual(thk.strip_ansi(s), "hello")
        self.assertEqual(thk.visible_len(s), 5)

    def test_term_width_and_wrap_plain_text(self) -> None:
        w = thk.term_width(default=76, min_w=42, max_w=108)
        self.assertTrue(42 <= w <= 108)
        text = "one two three four five six seven"
        lines = thk.wrap_plain_text(text, width=12)
        self.assertGreater(len(lines), 1)
        self.assertEqual(" ".join(lines).split(), text.split())

    def test_wrap_and_style_plain(self) -> None:
        out = thk.style("ok", color_key="plain")
        self.assertIn("ok", out)
        sp = thk.wrap_spans([("hello world test", "plain")], width=10)
        self.assertGreaterEqual(len(sp), 1)


if __name__ == "__main__":
    unittest.main()
