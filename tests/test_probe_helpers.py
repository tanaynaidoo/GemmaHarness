import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import probe_helpers as PH

class TestG30ProbeHelpers(unittest.TestCase):
    def test_memory_breakdown(self):
        mb = PH.read_memory_breakdown()
        self.assertIsInstance(mb, dict)
        self.assertGreater(len(mb), 0)

if __name__ == "__main__":
    unittest.main()
