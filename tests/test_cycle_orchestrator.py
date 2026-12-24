import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import cycle_orchestrator as CO

class TestP3CycleOrchestrator(unittest.TestCase):
    def test_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "a.py"
            bdir = Path(td) / "baks"
            bdir.mkdir()
            fp.write_text("X = 1\n", encoding="utf-8")
            bkp = CO._backup_file(fp, bdir, "a.py")
            fp.write_text("X = 2\n", encoding="utf-8")
            CO._restore_file(fp, bkp)
            self.assertIn("X = 1", fp.read_text(encoding="utf-8"))

    def test_format_summary_callable(self):
        self.assertTrue(callable(CO.run_autonomous_cycle))
        self.assertIsInstance(CO.format_cli_cycle_summary({"run_id": "r1", "status": "ok"}), str)

if __name__ == "__main__": unittest.main()
