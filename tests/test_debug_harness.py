import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import debug_harness as DH

class TestDebugHarnessV05(unittest.TestCase):
    def test_helpers(self):
        self.assertGreater(DH._read_mem_available_kb(), 0)
        tasks = DH.parse_tasks("lint,test")
        self.assertIsNotNone(tasks)
        bd = DH.emit_failure_breakdown("s1", "boom", "t1")
        self.assertIsNotNone(bd)

if __name__ == "__main__":
    unittest.main()
