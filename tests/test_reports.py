import pathlib, sys, tempfile, unittest
LIB = pathlib.Path(__file__).resolve().parent.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import reports as RP

class TestP4Reports(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def _seed4(self):
        RP.record_report("audit", "SQLite Integrity Check", "Quick check passed across all eleven databases with zero freelist pages.", scope="state/p4", severity="info", payload={"bad": 0}, source_cycle="t1", report_id="r_audit", root=self.root)
        RP.record_report("impasse", "Blocked Legacy Refactor", "Halted destructive edit after missing contract signature on hub module.", scope="lib/legacy.py", severity="high", payload={"options": 2}, source_cycle="t1", report_id="r_impasse", root=self.root)
        RP.record_report("benchmark", "Latency Tune Comparison", "Synchronous normal pragma reduced suite duration by forty five percent.", scope="tests", severity="info", payload={"delta_ms": -4203.1}, source_cycle="t1", report_id="r_bench", root=self.root)
        RP.record_report("gap_scan", "AST Scanner Findings", "Identified untested legacy hub modules needing isolated characterization tests.", scope="lib", severity="medium", payload={"count": 10}, source_cycle="t1", report_id="r_gap", root=self.root)

    def test_record_list_get_and_update(self):
        self._seed4()
        all_r = RP.list_reports(root=self.root)
        self.assertEqual(len(all_r), 4)
        imp = RP.list_reports(kind="impasse", root=self.root)
        self.assertEqual(len(imp), 1)
        self.assertEqual(imp[0]["report_id"], "r_impasse")
        got = RP.get_report("r_bench", root=self.root)
        self.assertIsNotNone(got)
        self.assertEqual(got["payload"]["delta_ms"], -4203.1)
        RP.record_report("benchmark", "Latency Tune Updated", "Updated delta after second verification pass.", scope="tests", severity="info", payload={"delta_ms": -4500.0}, source_cycle="t2", report_id="r_bench", root=self.root)
        got2 = RP.get_report("r_bench", root=self.root)
        self.assertEqual(got2["title"], "Latency Tune Updated")
        self.assertEqual(got2["payload"]["delta_ms"], -4500.0)
        self.assertEqual(len(RP.list_reports(root=self.root)), 4)

    def test_fts_search_and_empty_miss(self):
        self._seed4()
        hits = RP.search_reports("synchronous pragma duration", root=self.root)
        self.assertTrue(len(hits) >= 1)
        self.assertEqual(hits[0]["report_id"], "r_bench")
        self.assertGreater(hits[0]["score"], 0.0)
        self.assertEqual(RP.search_reports("zzznomatch999", root=self.root), [])
        self.assertEqual(RP.search_reports("(((bad fts syntax", root=self.root), [])
        self.assertEqual(RP.search_reports("   ", root=self.root), [])

    def test_invalid_kind_and_missing_db(self):
        self.assertEqual(RP.list_reports(root=self.root), [])
        self.assertEqual(RP.search_reports("anything", root=self.root), [])
        self.assertIsNone(RP.get_report("nope", root=self.root))
        for bad in ("../escape", "UPPER", "has space", "1bad", ""):
            with self.assertRaises(ValueError):
                RP.record_report(bad, "t", "s", root=self.root)

if __name__ == "__main__":
    unittest.main()
