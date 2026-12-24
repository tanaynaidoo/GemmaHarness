"""Isolated tests for lib/feedback_promote.py."""
from __future__ import annotations
import json, sqlite3, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import feedback_promote as fb
import skill_store as st


def _seed(base: Path) -> None:
    p4, cfg = base / "state" / "p4", base / "config"
    p4.mkdir(parents=True, exist_ok=True); cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "core_manifest.json").write_text(json.dumps({"files": {"lib/sealed_v1.py": "abc"}}), encoding="utf-8")
    con = sqlite3.connect(p4 / "cycle_state.sqlite", timeout=5)
    try:
        con.execute("CREATE TABLE cycle_runs (id INTEGER PRIMARY KEY, run_id TEXT, status TEXT, target TEXT, dag TEXT, summary TEXT, verify_suite TEXT)")
        con.execute("CREATE TABLE failure_budget (target TEXT PRIMARY KEY, fail_count INTEGER, last_reason TEXT)")
        con.executemany("INSERT INTO cycle_runs (run_id,status,target,dag,summary,verify_suite) VALUES (?,?,?,?,?,?)", [
            ("r1", "applied_verified", "lib/group_runner.py", "dag_refactor", "Added timeout=5", "test_p1"),
            ("r2", "planned_dry_run", "lib/memory.py", "dag_cov", "Dry run", ""),
            ("r3", "rolled_back", "lib/foo.py", "dag_refactor", "Failed verify", ""),
            ("r4", "applied_verified", "lib/sealed_v1.py", "dag_refactor", "Blocked frozen", ""),
            ("r5", "applied_verified", "", "dag_refactor", "Missing target", ""),
        ])
        con.executemany("INSERT INTO failure_budget VALUES (?,?,?)", [
            ("lib/stubborn.py", 3, "timeout_exhausted"),
            ("lib/once.py", 1, "transient"),
        ])
        con.commit()
    finally:
        con.close()
    con = sqlite3.connect(p4 / "test_ledger.sqlite", timeout=5)
    try:
        con.execute("CREATE TABLE suite_runs (id INTEGER PRIMARY KEY, ledger_run_id TEXT, suite TEXT, ok INTEGER)")
        con.executemany("INSERT INTO suite_runs (ledger_run_id,suite,ok) VALUES (?,?,?)", [
            ("run1", "test_a", 0), ("run2", "test_a", 1), ("run2", "test_b", 0),
        ])
        con.commit()
    finally:
        con.close()


class TestFeedbackPromote(unittest.TestCase):
    def test_summarize(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            b = Path(td); _seed(b)
            s = fb.summarize_feedback(root=b)
            self.assertEqual((s["total_runs"], s["verified_candidates"], s["bad_suites"]), (5, 3, ["test_b"]))
            self.assertEqual([x["target"] for x in s["impasse_targets"]], ["lib/stubborn.py"])

    def test_promote_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            b = Path(td); _seed(b)
            dr = fb.promote_verified_recipes(root=b, dry_run=True, source_cycle="t1")
            self.assertEqual(dr["promoted_count"], 1)
            self.assertFalse((b / "state" / "p4" / "skills" / "recipes_repair.sqlite").exists())
            r1 = fb.promote_verified_recipes(root=b, dry_run=False, source_cycle="t1")
            self.assertEqual(r1["promoted_count"], 1)
            self.assertEqual({x["reason"] for x in r1["skipped"]}, {"frozen_target_blocked", "missing_target_or_summary"})
            self.assertIn("timeout=5", st.get_entry("recipes_repair", r1["promoted_ids"][0], root=b)["body"])
            r2 = fb.promote_verified_recipes(root=b, dry_run=False, source_cycle="t2")
            self.assertEqual(r2["promoted_count"], 0)
            self.assertIn("already_promoted", {x["reason"] for x in r2["skipped"]})
            con = sqlite3.connect(f"file:{b}/state/p4/reports.sqlite?mode=ro", uri=True, timeout=5)
            try:
                self.assertEqual(con.execute("SELECT count(*) FROM reports WHERE kind='feedback_promote'").fetchone()[0], 2)
            finally:
                con.close()

    def test_empty_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            b = Path(td)
            self.assertEqual(fb.summarize_feedback(root=b)["total_runs"], 0)
            self.assertEqual(fb.promote_verified_recipes(root=b, dry_run=True)["promoted_count"], 0)


if __name__ == "__main__":
    unittest.main()
