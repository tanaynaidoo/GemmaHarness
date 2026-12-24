import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import group_runner as GR

class TestP1GroupRunner(unittest.TestCase):
    def test_resolve_and_lint(self):
        r = GR.resolve_harness_root()
        self.assertTrue(Path(r).exists())
        bad = GR.lint_undefined_names("def f():\n    return missing_var_xyz\n", "t.py")
        self.assertIsNotNone(bad)
        ok = GR.lint_undefined_names("def f(x):\n    return x + 1\n", "t.py")
        self.assertEqual(len(ok) if isinstance(ok, (list, tuple, set)) else 0, 0)

if __name__ == "__main__":
    unittest.main()
