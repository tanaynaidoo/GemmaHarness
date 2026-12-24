import importlib, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

class Test_harness_state_vars(unittest.TestCase):
    def test_import_and_exports(self):
        m = importlib.import_module("harness_state_vars")
        pub = [k for k in dir(m) if not k.startswith("_")]
        self.assertGreater(len(pub), 0)

if __name__ == "__main__":
    unittest.main()
