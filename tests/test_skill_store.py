"""Isolated unit tests for generic SQLite skill store (Phase 4 Cycle 4)."""
from __future__ import annotations
import sqlite3, sys, tempfile, unittest
from pathlib import Path

ROOT = Path.home() / "Gemini/harness"
if str(ROOT / "lib") not in sys.path: sys.path.insert(0, str(ROOT / "lib"))
import skill_store as store

class TestSkillStore(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        store.ensure_bank("demo_bank", domain="demo", description="test bank", tags="demo qa", root=self.root)
        self.rows = [
            {"id":"d_except_swallow","title":"Silent broad exception swallow","category":"reliability","severity":"high",
             "tags":"except pass error hidden","signal_kind":"regex","signal_pattern":r"except\s+Exception\s*:\s*pass",
             "body":"Catching Exception and passing hides real failures and blocks diagnosis.",
             "example":"except ValueError as e: raise RuntimeError(str(e))","verify_hint":"Verify error path."},
            {"id":"d_atomic_write","title":"Atomic tmp write and replace","category":"safety","severity":"medium",
             "tags":"write atomic tmp replace","signal_kind":"ast","signal_pattern":"write_text_without_replace",
             "body":"Write to sibling .tmp file, compile check, then os.replace.",
             "example":"tmp.write_text(src); os.replace(tmp, dst)","verify_hint":"Check partial write."},
            {"id":"d_ro_uri","title":"Read-only SQLite URI mode","category":"sqlite","severity":"medium",
             "tags":"sqlite uri readonly mode","body":"Open read queries with mode=ro to avoid lock contention."},
            {"id":"d_low_ram","title":"Stream large query results","category":"memory","severity":"medium",
             "tags":"stream cursor memory flat","body":"Iterate cursors instead of calling fetchall on big tables."},
        ]
        store.upsert_entries("demo_bank", self.rows, root=self.root)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_idempotent_upsert_and_stats(self) -> None:
        s1 = store.bank_stats("demo_bank", root=self.root)
        s2 = store.upsert_entries("demo_bank", self.rows, root=self.root)
        self.assertEqual(s1["rows"], 4)
        self.assertEqual(s2["changed"], 0)
        self.assertEqual(s1["content_sha12"], s2["content_sha12"])

    def test_fts_ranking_and_empty_miss(self) -> None:
        hits = store.search_bank("demo_bank", "broad exception swallow", root=self.root)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], "d_except_swallow")
        self.assertGreater(hits[0]["score"], 0.0)
        self.assertEqual(store.search_bank("demo_bank", "qqqnonexistent777", root=self.root), [])

    def test_ro_rejects_writes_and_regex_matches(self) -> None:
        c = store.open_ro(store.bank_path("demo_bank", root=self.root))
        try:
            with self.assertRaises(sqlite3.OperationalError):
                c.execute("DELETE FROM entries")
        finally:
            c.close()
        hits = store.match_regex("demo_bank", "try:\n  x()\nexcept Exception: pass", root=self.root)
        self.assertEqual([h["id"] for h in hits], ["d_except_swallow"])

    def test_multi_bank_fanout_and_name_guard(self) -> None:
        store.ensure_bank("second_bank", domain="second", tags="refactor", root=self.root)
        store.upsert_entries("second_bank", [
            {"id":"s_guard_clause","title":"Flatten nested branches with guard clauses","category":"control_flow",
             "tags":"nesting early return guard","body":"Use early returns to eliminate deep indentation."},
            {"id":"s_extract","title":"Extract cohesive helper","category":"decomp","body":"Isolate focused helper."},
            {"id":"s_table","title":"Data table lookup","category":"data","body":"Replace long branches with rows."},
            {"id":"s_probe","title":"Signature contract probe","category":"contracts","body":"Inspect live args."},
        ], root=self.root)
        fan = store.search_banks("early return guard", root=self.root)
        self.assertEqual(fan[0]["bank"], "second_bank")
        self.assertEqual(fan[0]["id"], "s_guard_clause")
        with self.assertRaises(ValueError):
            store.bank_path("../escape", root=self.root)

if __name__ == "__main__":
    unittest.main()
