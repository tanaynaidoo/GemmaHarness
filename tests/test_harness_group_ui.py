import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import harness_group_ui as HGU


class TestHarnessGroupUi(unittest.TestCase):
    def test_read_avail_kb(self):
        kb = HGU._read_avail_kb()
        self.assertIsInstance(kb, int)
        self.assertGreater(kb, 0)

    def test_build_offline_group_plan(self):
        plan = HGU.build_offline_group_plan("check status", ["lint", "test"], needs_external_api=False)
        self.assertIsInstance(plan, dict)
        for key in ("goal", "group_id", "honesty_note", "impasse_report", "ok", "tasks"):
            self.assertIn(key, plan)
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["goal"], "check status")

    def test_process_prompt_block_offline(self):
        res = HGU.process_prompt_block_offline("hello offline")
        self.assertIsInstance(res, dict)
        for key in ("count", "entries", "ok", "thought_mode"):
            self.assertIn(key, res)
        self.assertTrue(res["ok"])


if __name__ == "__main__":
    unittest.main()
