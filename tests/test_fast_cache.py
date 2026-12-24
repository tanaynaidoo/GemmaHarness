import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fast_cache as FC

class TestP2FastCache(unittest.TestCase):
    def test_clear_and_callable(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "c.json"
            fp.write_text("{}", encoding="utf-8")
            FC.clear_caches(fp)
        self.assertTrue(callable(FC.cached_repo_scan))

if __name__ == "__main__": unittest.main()
