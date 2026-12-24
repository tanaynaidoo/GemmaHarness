import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import session_store as SS

class TestSessionStore(unittest.TestCase):
    def test_callables_and_settings(self):
        for fn in ("ensure_instance_dir", "next_instance_name", "record_instance_observation", "load_settings", "save_settings"):
            self.assertTrue(callable(getattr(SS, fn)))
        self.assertIsInstance(SS.load_settings(), dict)

if __name__ == "__main__": unittest.main()
