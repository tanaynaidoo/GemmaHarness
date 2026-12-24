"""Companion unit tests for Cycle 35 grammar & error unification."""
from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path.home() / "Gemini" / "harness"
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))


class TestP4GrammarV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.eh = importlib.import_module("error_hints")
        cls.gram = importlib.import_module("grammar")
        cls.br = importlib.import_module("brain_bridge")
        cls.sm = importlib.import_module("self_model")

    def test_error_hints_traceback_and_rc(self) -> None:
        tb = "Traceback (most recent call last):\n  File 'a.py', line 1\nKeyError: 'x'"
        c1 = self.eh.classify_error_cue(tb)
        self.assertTrue(c1["matched"])
        self.assertTrue(c1["is_traceback"])
        self.assertTrue(c1["is_error"])
        self.assertEqual(c1["intent"], "diagnose_error")
        self.assertIn("tb_header", c1["rules"])
        self.assertIn("py_exc", c1["rules"])
        c2 = self.eh.classify_error_cue("TimeoutExpired: rc=124 in tests/run.py without touching g1")
        self.assertEqual(c2["intent"], "diagnose_error")
        self.assertIn("exit_rc", c2["rules"])
        self.assertIn("g1", c2["negations"])
        self.assertTrue(c2["prefers_readonly"])

    def test_error_hints_regression_tests_and_plain(self) -> None:
        r1 = self.eh.classify_error_cue("fix the failing regression caused by KeyError in lib/a.py")
        self.assertEqual(r1["intent"], "fix_regression")
        r2 = self.eh.classify_error_cue("add unit tests for lib/memory.py")
        self.assertEqual(r2["intent"], "add_tests")
        p0 = self.eh.classify_error_cue("explain how dag orders steps")
        self.assertFalse(p0["matched"])
        self.assertFalse(p0["is_error"])
        self.assertEqual(self.eh.should_override_intent("plan", r1), ("plan", "grammar_base"))
        self.assertEqual(self.eh.should_override_intent("explain", r1), ("fix_regression", "grammar_error_hints_v1"))

    def test_grammar_extract_frame_unified(self) -> None:
        fr_err = self.gram.extract_frame("TimeoutExpired: rc=124 in tests/run.py without touching g1")
        self.assertEqual(fr_err["intent"], "diagnose_error")
        self.assertEqual(fr_err["intent_source"], "grammar_error_hints_v1")
        self.assertIn("approval_gate", fr_err)
        self.assertTrue(fr_err["error_cue"]["is_error"])
        fr_exp = self.gram.extract_frame("explain how dag works")
        self.assertEqual(fr_exp["intent"], "explain")
        self.assertEqual(fr_exp["intent_source"], "grammar_base")

    def test_bridge_and_grammar_agree(self) -> None:
        res = self.br.analyze_prompt("TimeoutExpired: rc=124 in tests/run.py without touching g1", root=ROOT)
        self.assertEqual(res["intent"], "diagnose_error")
        self.assertEqual(res["grammar_intent"], "diagnose_error")
        self.assertEqual(res["intent_source"], "grammar_error_hints_v1")
        self.assertTrue(res["error_cue"]["is_error"])

    def test_self_model_tracks_28(self) -> None:
        rep = self.sm.build_self_model(root=ROOT)
        self.assertIn("error_hints", rep["subsystems"])
        self.assertGreaterEqual(len(rep["subsystems"]), 28)
        self.assertEqual(sum(1 for v in rep["subsystems"].values() if v), len(rep["subsystems"]))


def run_all() -> bool:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestP4GrammarV2)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if run_all() else 1)
