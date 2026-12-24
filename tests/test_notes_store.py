import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import notes_store as NS

class TestNotesStore(unittest.TestCase):
    def test_slug(self):
        sl = NS._slug("Hello World 2026!")
        self.assertIsInstance(sl, str)
        self.assertNotIn(" ", sl)
        self.assertIn("hello", sl.lower())

if __name__ == "__main__":
    unittest.main()
