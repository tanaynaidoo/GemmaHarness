import pathlib, sys, tempfile, unittest
LIB = pathlib.Path(__file__).resolve().parent.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import ast_scanner as SC
import reports as RP

class TestP4AstScanner(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._td.name)
        (self.root / "lib").mkdir()

    def tearDown(self):
        self._td.cleanup()

    def test_detects_rules_and_clean_file(self):
        (self.root / "lib" / "clean.py").write_text("def ok(x):\n    return x + 1\n", "utf-8")
        long_body = "\n".join("    x += 1" for _ in range(82))
        bad = (
            "import sqlite3, subprocess\n"
            "def bad(cmd):\n"
            "    x = 0\n"
            f"{long_body}\n"
            "    try:\n"
            "        subprocess.run(cmd, shell=True)\n"
            "        eval('1+1')\n"
            "        return sqlite3.connect('a.db')\n"
            "    except:\n"
            "        return x\n"
        )
        (self.root / "lib" / "bad.py").write_text(bad, "utf-8")
        (self.root / "lib" / "broken.py").write_text("def oops(:\n", "utf-8")
        res = SC.scan_dir("lib", root=self.root, enrich=False, persist=True, source_cycle="t1")
        self.assertEqual(res["files_scanned"], 3)
        self.assertEqual(res["counts"].get("bare_except"), 1)
        self.assertEqual(res["counts"].get("shell_true"), 1)
        self.assertEqual(res["counts"].get("eval_exec"), 1)
        self.assertEqual(res["counts"].get("sqlite_connect"), 1)
        self.assertEqual(res["counts"].get("long_func_gt80"), 1)
        self.assertEqual(res["counts"].get("syntax_error"), 1)
        self.assertIn("report", res)
        got = RP.get_report(res["report"]["report_id"], root=self.root)
        self.assertEqual(got["severity"], "high")
        self.assertEqual(got["payload"]["total_findings"], 6)

    def test_rejects_traversal_dir(self):
        with self.assertRaises(ValueError):
            SC.scan_dir("../outside", root=self.root, enrich=False)
        with self.assertRaises(ValueError):
            SC.scan_dir("missing_dir", root=self.root, enrich=False)

if __name__ == "__main__":
    unittest.main()
