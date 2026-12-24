import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import token_tracker as TT

class TestTokenTracker(unittest.TestCase):
    def test_estimate_and_agg(self):
        self.assertGreater(TT.estimate_tokens_from_chars(400), 0)
        self.assertEqual(TT.estimate_tokens_from_chars(0), 0)
        agg = TT._agg_subset([])
        self.assertIsInstance(agg, dict)

if __name__ == "__main__":
    unittest.main()
