"""Companion unit tests for Cycle 40 Phase 3 manifest truth gate & drift check."""
import shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path.home() / "Gemini" / "harness"
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import readiness_audit as aud


class TestP4Phase3Audit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="aud_t40_"))
        (self.tmp / "lib").mkdir(parents=True)
        (self.tmp / "lib" / "p4_demo.py").write_text("X = 1\n", "utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mock_rep(self, unidx=None):
        return {
            "missing_tables": [], "missing_seed_shas": [], "false_pos_untested": 0,
            "unindexed_modules": unidx or [], "subsystems": {"p4_demo": True},
            "brain_health": 1.0, "repo_coverage": 0.4,
            "pending_approvals": {"high_sev_gaps": 10, "proposed_gaps": 64},
        }

    def test_gate_blocks_on_failing_suite(self) -> None:
        with mock.patch.object(aud.cfg, "guard_v1_and_g1", return_value={"ok": True}), \
             mock.patch.object(aud.sr, "ledger_summary", return_value={"failing": ["test_x"], "never_run": [], "passing": 0, "total_suites": 1, "total_tests_last": 1}), \
             mock.patch.object(aud.sm, "build_self_model", return_value=self._mock_rep()):
            res = aud.save_manifest(self.tmp)
        self.assertFalse(res["ok"])
        self.assertFalse(res["saved"])
        self.assertFalse(aud.manifest_path(self.tmp).exists())

    def test_save_and_detect_drift(self) -> None:
        with mock.patch.object(aud.cfg, "guard_v1_and_g1", return_value={"ok": True, "v1_files": 18, "g1_marker": "529fbeaf34b7"}), \
             mock.patch.object(aud.sr, "ledger_summary", return_value={"failing": [], "never_run": [], "passing": 1, "total_suites": 1, "total_tests_last": 3}), \
             mock.patch.object(aud.sm, "build_self_model", return_value=self._mock_rep()):
            res = aud.save_manifest(self.tmp)
        self.assertTrue(res["ok"], res)
        self.assertTrue(aud.verify_manifest(self.tmp)["ok"])
        (self.tmp / "lib" / "p4_demo.py").write_text("X = 2\n", "utf-8")
        v = aud.verify_manifest(self.tmp)
        self.assertFalse(v["ok"])
        self.assertEqual(v["drifted"], ["lib/p4_demo.py"])


def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(TestP4Phase3Audit)
    ).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if run_all() else 1)
