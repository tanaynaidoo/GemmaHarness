import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import command_skills as CSK

class TestG21CommandSkills(unittest.TestCase):
    def test_mem_available_kb(self):
        kb = CSK._mem_available_kb()
        self.assertIsInstance(kb, int)
        self.assertGreater(kb, 0)

    def test_iter_py_and_find_symbols(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mod_a.py"
            p.write_text("def alpha_fn(x):\n    return x\n", encoding="utf-8")
            files = list(CSK._iter_py_files(Path(td)))
            self.assertEqual(len(files), 1)
            res = CSK.skill_find_symbols("alpha_fn", Path(td), limit=5)
            self.assertIn("alpha_fn", str(res))

    def test_grep_files(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "mod_b.py").write_text("# MARKER_42\n", encoding="utf-8")
            res = CSK.skill_grep_files("MARKER_42", Path(td), limit=5)
            self.assertIn("MARKER_42", str(res))

if __name__ == "__main__":
    unittest.main()
