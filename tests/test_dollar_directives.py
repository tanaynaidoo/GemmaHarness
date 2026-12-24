import os, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import dollar_directives as DD

class TestG28DollarDirectives(unittest.TestCase):
    def test_extract_dollar_clauses(self):
        clauses = DD.extract_dollar_clauses("$$$create a.py [[x=1]] $$run a.py")
        self.assertIsInstance(clauses, list)
        self.assertGreaterEqual(len(clauses), 2)
        self.assertEqual(DD.extract_dollar_clauses("plain text"), [])

    def test_safe_script_path_stays_inside_scripts_dir(self):
        ok = DD._safe_script_path("hello_test.py")
        self.assertTrue(ok.endswith("hello_test.py"))
        bad = DD._safe_script_path("../../etc/passwd")
        self.assertEqual(os.path.dirname(bad), os.path.dirname(ok))
        self.assertTrue(bad.endswith(".py"))
        self.assertEqual(os.path.commonpath([bad, DD.SCRIPTS_DIR]), os.path.abspath(DD.SCRIPTS_DIR))

    def test_empty_or_non_string(self):
        self.assertEqual(DD.extract_dollar_clauses(""), [])
        self.assertEqual(DD.extract_dollar_clauses(None), [])

if __name__ == "__main__":
    unittest.main()
