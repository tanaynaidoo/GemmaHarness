import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import mem_guard as MG

class TestMemGuardV1(unittest.TestCase):
    def test_read_meminfo(self):
        mi = MG.read_meminfo()
        self.assertIsInstance(mi, dict)
        self.assertTrue(len(mi) > 0)

    def test_check_memory_headroom(self):
        self.assertIsNotNone(MG.check_memory_headroom(1, 0, 2))

    def test_require_memory_headroom_tiny(self):
        res = MG.require_memory_headroom(1, 0)
        self.assertTrue(res is None or isinstance(res, (bool, dict, tuple)))

if __name__ == "__main__":
    unittest.main()
