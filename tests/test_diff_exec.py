"""Companion unit tests for Cycle 36 transactional diff executor."""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path.home() / "Gemini" / "harness"
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import diff_exec as dex
import payload_guard as guard
import self_model as sm
import test_coverage as tc


class TestP4DiffExecV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="dex_t36_"))
        (self.tmp / "lib").mkdir(parents=True)
        (self.tmp / "tests").mkdir(parents=True)
        (self.tmp / "bin").mkdir(parents=True)
        self.mod = self.tmp / "lib" / "sample_mod.py"
        self.orig = "def f(x):\n    return x + 1\n"
        self.mod.write_text(self.orig, "utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_preview_diff_readonly_and_stale_sha(self) -> None:
        base_sha = guard.sha12_text(self.orig)
        new_s = "def f(x):\n    return x + 2\n"
        p = dex.preview_diff("lib/sample_mod.py", new_s, root=self.tmp, expected_base_sha12=base_sha)
        self.assertTrue(p["ok"])
        self.assertEqual((p["added"], p["removed"]), (1, 1))
        self.assertIn("-    return x + 1", p["diff"])
        self.assertEqual(self.mod.read_text("utf-8"), self.orig)
        bad = dex.preview_diff("lib/sample_mod.py", new_s, root=self.tmp, expected_base_sha12="000000000000")
        self.assertFalse(bad["ok"])
        self.assertFalse(bad["base_match"])

    def test_blocks_approval_protected_and_escape(self) -> None:
        edits = [{"path": "lib/sample_mod.py", "new_src": "def f(x):\n    return 9\n"}]
        r = dex.apply_transaction(edits, "t_noapp", approval_granted=False, root=self.tmp)
        self.assertEqual(r["status"], "BLOCKED_APPROVAL")
        self.assertEqual(self.mod.read_text("utf-8"), self.orig)
        p_esc = dex.preview_diff("../outside.py", "x=1\n", root=self.tmp)
        self.assertFalse(p_esc["ok"])
        p_v1 = dex.preview_diff("lib/core_seal.py", "x=1\n", root=self.tmp)
        self.assertFalse(p_v1["ok"])
        self.assertTrue(p_v1["protected"])

    def test_apply_commit_and_audit(self) -> None:
        new_s = "def f(x):\n    return x * 2\n"
        edits = [
            {"path": "lib/sample_mod.py", "new_src": new_s},
            {"path": "lib/helper_new.py", "new_src": "VAL = 42\n"},
        ]
        with mock.patch.object(dex.cfg, "guard_v1_and_g1", return_value={"ok": True}):
            r = dex.apply_transaction(edits, "t_commit", approval_granted=True, gate_fn=lambda: True, root=self.tmp)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["status"], "COMMITTED")
        self.assertEqual(self.mod.read_text("utf-8"), new_s)
        self.assertTrue((self.tmp / "lib" / "helper_new.py").is_file())
        self.assertTrue(Path(r["audit_path"]).is_file())

    def test_auto_rollback_on_gate_fail(self) -> None:
        edits = [
            {"path": "lib/sample_mod.py", "new_src": "def f(x):\n    return -1\n"},
            {"path": "lib/temp_created.py", "new_src": "TMP = True\n"},
        ]
        with mock.patch.object(dex.cfg, "guard_v1_and_g1", return_value={"ok": True}):
            r = dex.apply_transaction(edits, "t_rb", approval_granted=True, gate_fn=lambda: False, root=self.tmp)
        self.assertFalse(r["ok"])
        self.assertEqual(r["status"], "ROLLED_BACK")
        self.assertEqual(r["error"], "gate_fn_failed")
        self.assertEqual(self.mod.read_text("utf-8"), self.orig)
        self.assertFalse((self.tmp / "lib" / "temp_created.py").exists())
        self.assertEqual(r["rollback"]["restored"], ["lib/sample_mod.py"])
        self.assertEqual(r["rollback"]["removed"], ["lib/temp_created.py"])

    def test_preflight_syntax_and_cmd_gate_rollback(self) -> None:
        bad = [{"path": "lib/sample_mod.py", "new_src": "def f(:\n"}]
        r1 = dex.apply_transaction(bad, "t_syn", approval_granted=True, root=self.tmp)
        self.assertEqual(r1["status"], "BLOCKED_PREFLIGHT")
        self.assertEqual(self.mod.read_text("utf-8"), self.orig)
        edits = [{"path": "lib/sample_mod.py", "new_src": "def f(x):\n    return 0\n"}]
        with mock.patch.object(dex.cfg, "guard_v1_and_g1", return_value={"ok": True}):
            r2 = dex.apply_transaction(edits, "t_cmd", approval_granted=True,
                                       gate_cmd=[sys.executable, "-c", "raise SystemExit(3)"], root=self.tmp)
        self.assertEqual(r2["status"], "ROLLED_BACK")
        self.assertEqual(r2["error"], "gate_cmd_rc=3")
        with mock.patch.object(dex.cfg, "guard_v1_and_g1", return_value={"ok": False}):
            r3 = dex.apply_transaction(edits, "t_seal", approval_granted=True, root=self.tmp)
        self.assertEqual(r3["status"], "ROLLED_BACK")
        self.assertEqual(r3["error"], "seal_guard_failed")
        self.assertEqual(self.mod.read_text("utf-8"), self.orig)

    def test_tcov_detects_importlib_and_self_29(self) -> None:
        tf = self.tmp / "tests" / "test_dyn.py"
        tf.write_text('import importlib\nm = importlib.import_module("error_hints")\n', "utf-8")
        mods = tc._imports_in_file(tf)
        self.assertIn("error_hints", mods)
        rep = sm.build_self_model(root=ROOT)
        self.assertIn("diff_exec", rep["subsystems"])
        self.assertGreaterEqual(len(rep["subsystems"]), 29)
        self.assertEqual(sum(1 for v in rep["subsystems"].values() if v), len(rep["subsystems"]))


def run_all() -> bool:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestP4DiffExecV2)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if run_all() else 1)
