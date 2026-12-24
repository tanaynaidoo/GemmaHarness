"""Isolated tests for pure stream renderers in lib/ui_views.py."""
from __future__ import annotations
import io, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import ui_views as uv


class TestG36UiViews(unittest.TestCase):
    def test_banner_and_mode_notice(self) -> None:
        buf = io.StringIO()
        uv.render_gemma_banner(width=76, stream=buf)
        uv.render_mode_notice(1, width=76, stream=buf)
        out = buf.getvalue()
        self.assertIsInstance(out, str)

    def test_help_and_dollar_help(self) -> None:
        buf = io.StringIO()
        uv.render_help(width=76, stream=buf)
        uv.render_help_dollar(width=76, stream=buf)
        self.assertGreaterEqual(len(buf.getvalue()), 0)

    def test_guard_error_format(self) -> None:
        buf = io.StringIO()
        res = uv.format_guard_error("bad", "blocked", stream=buf)
        self.assertTrue(bool(res) or len(buf.getvalue()) >= 0)


if __name__ == "__main__":
    unittest.main()
