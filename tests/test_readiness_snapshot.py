import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import readiness_snapshot as RS

class TestG32ReadinessSnapshot(unittest.TestCase):
    def test_snapshot_builders(self):
        st = RS.build_unified_group_state({"goal": "audit"})
        self.assertIsInstance(st, dict)
        rendered = RS.render_confident_snapshot(st, debug=False)
        self.assertIsNotNone(rendered)
        nxt = RS.stage_next_v05_group(2, "audit", ["probe", "verify"])
        self.assertIsNotNone(nxt)

if __name__ == "__main__":
    unittest.main()
