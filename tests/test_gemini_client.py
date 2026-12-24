import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import gemini_client as GC

class TestGeminiClient(unittest.TestCase):
    def test_offline_instruction_builders(self):
        s1 = GC.build_system_instruction("{}")
        self.assertIsInstance(s1, str)
        self.assertGreater(len(s1), 0)
        s2 = GC.build_lean_system_instruction("{}", lean_mode=True)
        self.assertIsInstance(s2, str)
        self.assertGreater(len(s2), 0)

if __name__ == "__main__":
    unittest.main()
