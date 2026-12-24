import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import dag as DAG
class TestP4Dag(unittest.TestCase):
    def test_topo(self):
        raw = [{"id": "b", "seq": 2, "deps": [1]}, {"id": "a", "seq": 1, "deps": []}]
        ordered, _ = DAG.topo_order(raw)
        self.assertEqual(len(ordered), 2)
    def test_single_and_callable(self):
        ordered, _ = DAG.topo_order([{"id": "only", "seq": 1, "deps": []}])
        self.assertEqual(len(ordered), 1)
        self.assertTrue(callable(DAG.execute_approved_run))
if __name__ == "__main__": unittest.main()
