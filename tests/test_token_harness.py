"""Isolated tests for pure helpers in lib/token_harness.py."""
from __future__ import annotations
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import token_harness as th


class TestTokenHarnessV05(unittest.TestCase):
    def test_payload_and_composition(self) -> None:
        fp = th.payload_footprint("hello world " * 20)
        self.assertIsInstance(fp, dict)
        bd = th.text_composition_breakdown("def foo():\n    return 42\n")
        self.assertIsInstance(bd, dict)

    def test_savings_and_framing(self) -> None:
        ms = th.measured_savings_summary("a" * 400, "a" * 100, 30, 10, 80)
        self.assertIsInstance(ms, dict)
        fs = th.framing_savings_tokens(1200, 400)
        self.assertIsInstance(fs, (int, float, dict))

    def test_cap_live_context(self) -> None:
        cap = th.cap_live_context("ask", "idx " * 50, "ctx " * 50, max_idx_chars=40, max_ctx_chars=40)
        self.assertIsNotNone(cap)


if __name__ == "__main__":
    unittest.main()
