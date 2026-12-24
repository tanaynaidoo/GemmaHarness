"""Isolated tests for lib/repo_self_model.py."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import repo_self_model as rsm


class TestRepoSelfModel(unittest.TestCase):
    def test_detect_root_explicit_and_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(rsm.detect_harness_root(td).resolve(), Path(td).resolve())
        self.assertTrue(rsm.detect_harness_root().exists())

    def test_build_and_summarize_temp_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            b = Path(td)
            (b / "lib").mkdir()
            (b / "tests").mkdir()
            (b / "lib" / "alpha.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
            (b / "tests" / "test_alpha.py").write_text("import alpha\n", encoding="utf-8")
            m = rsm.build_repo_self_model(str(b), use_cache=False)
            self.assertIsInstance(m, dict)
            s = rsm.summarize_self_model(m)
            self.assertIsInstance(s, str)
            self.assertGreater(len(s), 0)

    def test_live_self_model_smoke(self) -> None:
        m = rsm.build_repo_self_model(str(ROOT), use_cache=False)
        self.assertIsInstance(m, dict)
        self.assertGreater(len(rsm.summarize_self_model(m)), 5)


if __name__ == "__main__":
    unittest.main()
