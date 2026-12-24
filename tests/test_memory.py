"""Isolated tests for lib/memory.py using a temporary SQLite DB."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import memory as mem


class TestMemoryV1(unittest.TestCase):
    def test_notes_observations_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            con = mem.connect_db(str(Path(td) / "mem.sqlite"))
            try:
                mem.init_schema(con)
                nid = mem.upsert_note(con, "arch", "SQLite WAL", "Always enable WAL mode and timeout=5.", tags="sqlite,wal")
                self.assertIsInstance(nid, int)
                hits = mem.search_notes(con, "SQLite timeout", limit=4)
                self.assertGreaterEqual(len(hits), 1)
                rec = mem.list_recent_notes(con, limit=5)
                self.assertGreaterEqual(len(rec), 1)

                oid = mem.add_observation(con, "perf", "NORMAL sync halved latency", evidence="bench", confidence=0.9)
                self.assertIsInstance(oid, int)
                self.assertGreaterEqual(len(mem.list_recent_observations(con, limit=5)), 1)
            finally:
                con.close()

    def test_working_turns_prune_and_patterns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            con = mem.connect_db(str(Path(td) / "mem.sqlite"))
            try:
                mem.init_schema(con)
                for i in range(8):
                    mem.add_working_turn(con, "s1", "user", f"turn {i}")
                pruned = mem.prune_working_memory(con, "s1", keep_last=3)
                self.assertGreaterEqual(pruned, 1)
                mem.prune_all_working_memory(con, keep_last_per_session=2)
                mem.record_pattern(con, "add_timeout", "Add sqlite timeout", "timeout=5", saved_est=300)
                pat = mem.lookup_pattern(con, "add_timeout")
                self.assertIsNotNone(pat)
                ck = mem.checkpoint_wal(con)
                self.assertIsInstance(ck, str)
            finally:
                con.close()

    def test_index_and_find_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            b = Path(td)
            (b / "sample_mod.py").write_text("def compute_delta(a, b):\n    return b - a\n", encoding="utf-8")
            con = mem.connect_db(str(b / "mem.sqlite"))
            try:
                mem.init_schema(con)
                n = mem.index_code_symbols(con, roots=[str(b)])
                self.assertGreaterEqual(n, 1)
                found = mem.find_symbols(con, "compute_delta", limit=5)
                self.assertGreaterEqual(len(found), 1)
            finally:
                con.close()


if __name__ == "__main__":
    unittest.main()
