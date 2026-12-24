import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import token_cache as TC

class TestTokenCache(unittest.TestCase):
    def test_cache_key_deterministic(self):
        self.assertEqual(TC.cache_key("ns", "hello"), TC.cache_key("ns", "hello"))
        self.assertNotEqual(TC.cache_key("ns", "hello"), TC.cache_key("ns", "world"))

    def test_callables_present(self):
        self.assertTrue(callable(TC.get_cached))
        self.assertTrue(callable(TC.set_cached))
        self.assertTrue(callable(TC.record_usage))

if __name__ == "__main__":
    unittest.main()
