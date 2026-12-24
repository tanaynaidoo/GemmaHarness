"""Isolated tests for pure helpers in lib/think_token.py."""
from __future__ import annotations
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import think_token as tt


class TestThinkTokenV1(unittest.TestCase):
    def test_est_tokens_and_compact(self) -> None:
        self.assertGreater(tt.est_tokens("hello world from gemma harness"), 0)
        self.assertEqual(tt.est_tokens(""), 0)
        c = tt.compact_input("Please check lib/memory.py\n\nfor bugs")
        self.assertIsNotNone(c)

    def test_intent_and_symbol_extract(self) -> None:
        self.assertIsInstance(tt.has_code_lookup_intent("find def upsert_note in memory.py"), bool)
        syms = tt.extract_symbol_candidates("check cycle_runtime.py and upsert_note")
        self.assertIsInstance(syms, (list, tuple, set))

    def test_route_and_hydrate(self) -> None:
        r_cmd = tt.classify_local_route("/help")
        self.assertIsNotNone(r_cmd)
        self.assertEqual(r_cmd.get("intent"), "local_cmd:/help")
        r_num = tt.classify_local_route("42")
        self.assertIsNotNone(r_num)
        self.assertEqual(r_num.get("intent"), "lone_number")
        self.assertIsNone(tt.classify_local_route("status summary"))
        h = tt.hydrate_terse_output("ok=True", "status", already_complete=True)
        self.assertIsInstance(h, str)
        self.assertIn("ok=True", h)


if __name__ == "__main__":
    unittest.main()
