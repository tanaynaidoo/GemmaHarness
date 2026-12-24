"""Companion unit tests for Cycle 38 split-shard regression ledger."""
import shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path.home() / "Gemini" / "harness"
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import self_model as sm, suite_runner as sr


class TestP4LedgerV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ldg_t38_"))
        (self.tmp / "lib").mkdir(parents=True)
        (self.tmp / "tests").mkdir(parents=True)
        (self.tmp / "tests" / "test_p4_ok.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertEqual(1,1)\n", "utf-8"
        )
        (self.tmp / "tests" / "test_p4_bad.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_b(self): self.assertEqual(1,2)\n", "utf-8"
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_discover_run_and_persist(self) -> None:
        self.assertEqual(sr.discover_suites(self.tmp), ["test_p4_bad", "test_p4_ok"])
        ok = sr.run_suite("test_p4_ok", root=self.tmp)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["tests_run"], 1)
        bad = sr.run_suite("test_p4_bad", root=self.tmp)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["failures"], 1)
        self.assertIn("AssertionError", bad["tail"])
        sr.record_result(ok, "r1", "sha1", root=self.tmp)
        sr.record_result(bad, "r1", "sha1", root=self.tmp)
        s = sr.ledger_summary(root=self.tmp)
        self.assertEqual(s["passing"], 1)
        self.assertEqual(s["failing"], ["test_p4_bad"])
        self.assertEqual(s["flaky"], [])

    def test_flaky_detection_same_sha(self) -> None:
        sr.record_result({"suite": "test_p4_ok", "ok": True, "tests_run": 1, "failures": 0, "errors": 0, "duration_ms": 10}, "r1", "same12", root=self.tmp)
        sr.record_result({"suite": "test_p4_ok", "ok": False, "tests_run": 1, "failures": 1, "errors": 0, "duration_ms": 12}, "r2", "same12", root=self.tmp)
        s = sr.ledger_summary(root=self.tmp)
        self.assertIn("test_p4_ok", s["flaky"])

    def test_shards_cover_all_suites_once(self) -> None:
        all_s = sr.discover_suites(ROOT)
        seen = []
        for idx in range(4):
            seen.extend(sr.shard_suites(idx, 4, ROOT))
        self.assertEqual(sorted(seen), all_s)
        self.assertEqual(len(seen), len(set(seen)))

    def test_self_model_tracks_31(self) -> None:
        rep = sm.build_self_model(root=ROOT)
        self.assertIn("suite_runner", rep["subsystems"])
        self.assertGreaterEqual(len(rep["subsystems"]), 31)
        self.assertEqual(sum(1 for v in rep["subsystems"].values() if v), len(rep["subsystems"]))


def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(TestP4LedgerV2)
    ).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if run_all() else 1)
