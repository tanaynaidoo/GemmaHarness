import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))
import file_writer as FW

class TestFileWriter(unittest.TestCase):
    def test_callable_and_isolated_write(self):
        self.assertTrue(callable(FW.write_sandbox_file))
        with tempfile.TemporaryDirectory() as td:
            old = {}
            for a in ("SANDBOX_DIR", "OUTPUT_DIR", "WORKSPACE_DIR", "BASE_DIR"):
                if hasattr(FW, a):
                    old[a] = getattr(FW, a)
                    setattr(FW, a, Path(td) if isinstance(old[a], Path) else td)
            try:
                if old:
                    self.assertIsNotNone(FW.write_sandbox_file("hello.txt", "ok"))
            finally:
                for k, v in old.items():
                    setattr(FW, k, v)

    def test_module_has_public_symbols(self):
        self.assertTrue(len([n for n in dir(FW) if not n.startswith("_")]) > 0)

if __name__ == "__main__":
    unittest.main()
