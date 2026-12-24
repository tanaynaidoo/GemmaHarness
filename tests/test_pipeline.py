"""Companion unit tests for Cycle 39 dry-run pipeline, chunked staging & script suites."""
import base64, hashlib, shutil, sys, tempfile, unittest, zlib
from pathlib import Path

ROOT = Path.home() / "Gemini" / "harness"
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import pipeline as pipe, self_model as sm, stage as stg, suite_runner as sr


class TestP4PipelineV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pipe_t39_"))
        (self.tmp / "lib").mkdir(parents=True)
        (self.tmp / "tests").mkdir(parents=True)
        (self.tmp / "bin").mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pipeline_dry_run_end_to_end_readonly(self) -> None:
        tr = pipe.dry_run_pipeline(
            "TimeoutExpired: rc=124 in tests/run.py without touching g1",
            preview_edits=[{"path": "lib/sample_x.py", "new_src": "A = 1\n"}],
            root=ROOT,
        )
        self.assertTrue(tr["ok"])
        self.assertTrue(tr["dry_run"])
        self.assertEqual(tr["writes_performed"], 0)
        self.assertEqual(tr["intent"], "diagnose_error")
        self.assertTrue(tr["approval_required"])
        self.assertTrue(tr["dag_order"])
        self.assertTrue(tr["diff_plan"]["all_ok"])
        self.assertFalse((ROOT / "lib" / "sample_x.py").exists())
        self.assertIn("PIPE_DRY_RUN", pipe.render_trace(tr))

    def test_stage_chunked_roundtrip_and_corruption(self) -> None:
        src = "def hello():\n    return 'staged_ok'\n"
        b64 = base64.b64encode(zlib.compress(src.encode("utf-8"), 9)).decode("ascii")
        sha = hashlib.sha256(b64.encode("ascii")).hexdigest()[:12]
        mid = len(b64) // 2
        stg.begin_stage("s_ok", sha, 2, root=self.tmp)
        stg.add_chunk("s_ok", 0, b64[:mid], root=self.tmp)
        self.assertEqual(stg.assemble_stage("s_ok", root=self.tmp)["error"], "missing_chunks")
        stg.add_chunk("s_ok", 1, b64[mid:], root=self.tmp)
        res = stg.assemble_stage("s_ok", target_rel="lib/staged_mod.py", root=self.tmp)
        self.assertTrue(res["ok"], res)
        self.assertEqual((self.tmp / "lib" / "staged_mod.py").read_text("utf-8"), src)
        # Corrupt 1 char -> clean sha12_mismatch, target untouched
        bad_b64 = ("A" if b64[0] != "A" else "B") + b64[1:]
        stg.begin_stage("s_bad", sha, 1, root=self.tmp)
        stg.add_chunk("s_bad", 0, bad_b64, root=self.tmp)
        br = stg.assemble_stage("s_bad", target_rel="lib/should_not_exist.py", root=self.tmp)
        self.assertFalse(br["ok"])
        self.assertEqual(br["error"], "sha12_mismatch")
        self.assertFalse((self.tmp / "lib" / "should_not_exist.py").exists())
        stg.clean_stage("s_ok", root=self.tmp)

    def test_suite_runner_runs_script_suites(self) -> None:
        (self.tmp / "tests" / "test_p4_scr_ok.py").write_text("assert 2 + 2 == 4\nprint('SCR_OK')\n", "utf-8")
        (self.tmp / "tests" / "test_p4_scr_bad.py").write_text("raise AssertionError('boom')\n", "utf-8")
        r_ok = sr.run_suite("test_p4_scr_ok", root=self.tmp)
        self.assertTrue(r_ok["ok"], r_ok)
        self.assertEqual(r_ok["mode"], "script")
        self.assertEqual(r_ok["tests_run"], 1)
        r_bad = sr.run_suite("test_p4_scr_bad", root=self.tmp)
        self.assertFalse(r_bad["ok"])
        self.assertEqual(r_bad["mode"], "script")
        self.assertIn("boom", r_bad["tail"])

    def test_self_model_tracks_33_plus(self) -> None:
        rep = sm.build_self_model(root=ROOT)
        self.assertIn("pipeline", rep["subsystems"])
        self.assertIn("stage", rep["subsystems"])
        self.assertGreaterEqual(len(rep["subsystems"]), 33)
        self.assertEqual(sum(1 for v in rep["subsystems"].values() if v), len(rep["subsystems"]))


def run_all() -> bool:
    return unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(TestP4PipelineV2)
    ).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if run_all() else 1)
