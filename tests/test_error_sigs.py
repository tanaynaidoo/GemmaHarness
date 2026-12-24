import importlib, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

class Test_p4_error_sigs(unittest.TestCase):
    def test_import_and_exports(self):
        m = importlib.import_module("error_sigs")
        pub = [k for k in dir(m) if not k.startswith("_")]
        self.assertGreater(len(pub), 0)

if __name__ == "__main__":
    unittest.main()
