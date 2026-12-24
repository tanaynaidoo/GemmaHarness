"""Companion unit tests for Cycle 37 feedback & impasse memory loop."""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path.home() / "Gemini" / "harness"
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

import feedback_loop as fbl
import self_model as sm


def _init_db(rp: Path) -> None:
    dbp = rp / "state" / "p4" / "brain.sqlite"
    dbp.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(dbp))
    con.execute(
        "CREATE TABLE playbooks(playbook_id TEXT PRIMARY KEY, intent TEXT, title TEXT, "
        "summary TEXT, steps_json TEXT, checks_json TEXT, risk_level TEXT, "
        "requires_approval INT, prior_conf REAL, runs_ok INT, runs_fail INT)"
    )
    con.execute(
        "CREATE TABLE impasse_log(id INTEGER PRIMARY KEY AUTOINCREMENT, signature TEXT, "
        "stage TEXT, error_class TEXT, target TEXT, evidence TEXT, attempted_playbook TEXT, "
        "confidence_after REAL, proposed_system TEXT, recurrence_count INT, status TEXT, "
        "first_seen TEXT, last_seen TEXT)"
    )
    con.execute(
        "CREATE TABLE capability_gaps(gap_key TEXT PRIMARY KEY, severity TEXT, status TEXT, "
        "evidence TEXT, updated_at TEXT)"
    )
    con.execute(
        "CREATE TABLE approval_queue(approval_id TEXT PRIMARY KEY, run_id TEXT, step_seq INT, "
        "action TEXT, target TEXT, reason TEXT, rollback_rule TEXT, payload_json TEXT, "
        "status TEXT, created_at TEXT, decided_at TEXT, decision_note TEXT)"
    )
    con.execute(
        "CREATE TABLE feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, target TEXT, "
        "outcome TEXT, note TEXT, created_at TEXT)"
    )
    con.execute(
        "INSERT INTO playbooks VALUES('pb_test','fix','T','S','[]','[]','low',0,0.70,0,0)"
    )
    con.commit()
    con.close()


class TestP4FeedbackV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="fb_t37_"))
        (self.tmp / "lib").mkdir(parents=True)
        (self.tmp / "bin").mkdir(parents=True)
        _init_db(self.tmp)
        self.mod = self.tmp / "lib" / "a.py"
        self.orig = "X = 1\n"
        self.mod.write_text(self.orig, "utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_playbook_outcome_updates_conf_and_missing(self) -> None:
        r_miss = fbl.record_playbook_outcome("no_such_pb", True, root=self.tmp)
        self.assertFalse(r_miss["ok"])
        r1 = fbl.record_playbook_outcome("pb_test", False, note="fail1", root=self.tmp)
        self.assertTrue(r1["ok"])
        self.assertLess(r1["new_conf"], 0.70)
        self.assertEqual((r1["runs_ok"], r1["runs_fail"]), (0, 1))
        r2 = fbl.record_playbook_outcome("pb_test", True, note="ok1", root=self.tmp)
        self.assertGreater(r2["new_conf"], r1["new_conf"])
        self.assertEqual((r2["runs_ok"], r2["runs_fail"]), (1, 1))
        self.assertGreaterEqual(r2["new_conf"], 0.15)
        self.assertLessEqual(r2["new_conf"], 0.99)

    def test_impasse_recurrence_and_proposed_promotion(self) -> None:
        r1 = fbl.record_impasse("sig_a", "exec", "timeout", "lib/a.py", "rc=124",
                                attempted_playbook="pb_test", root=self.tmp)
        self.assertEqual(r1["recurrence_count"], 1)
        self.assertFalse(r1["promoted_gap"])
        r2 = fbl.record_impasse("sig_a", "exec", "timeout", "lib/a.py", "rc=124 again",
                                attempted_playbook="pb_test", root=self.tmp)
        self.assertEqual(r2["recurrence_count"], 2)
        self.assertTrue(r2["promoted_gap"])
        self.assertEqual(r2["gap_key"], "impasse:sig_a")
        s = fbl.summarize_feedback(root=self.tmp)
        self.assertEqual(s["promoted_impasse_gaps"], 1)
        con = sqlite3.connect(str(self.tmp / "state/p4/brain.sqlite"))
        st = con.execute("SELECT status FROM capability_gaps WHERE gap_key='impasse:sig_a'").fetchone()[0]
        con.close()
        self.assertEqual(st, "proposed")

    def test_execute_approved_tx_gate_and_feedback(self) -> None:
        edits = [{"path": "lib/a.py", "new_src": "X = 2\n"}]
        b0 = fbl.execute_approved_tx("r1", "ap_missing", edits, root=self.tmp)
        self.assertEqual(b0["status"], "BLOCKED_APPROVAL_QUEUE")
        self.assertEqual(b0["reason"], "missing")
        con = sqlite3.connect(str(self.tmp / "state/p4/brain.sqlite"))
        con.execute("INSERT INTO approval_queue VALUES('ap_pend','r1',1,'edit','lib/a.py','r','rb','{}','pending','','','')")
        con.execute("INSERT INTO approval_queue VALUES('ap_other','r_other',1,'edit','lib/a.py','r','rb','{}','approved','','','')")
        con.execute("INSERT INTO approval_queue VALUES('ap_ok','r1',1,'edit','lib/a.py','r','rb','{}','approved','','','')")
        con.commit()
        con.close()
        self.assertEqual(fbl.execute_approved_tx("r1", "ap_pend", edits, root=self.tmp)["reason"], "status=pending")
        self.assertEqual(fbl.execute_approved_tx("r1", "ap_other", edits, root=self.tmp)["reason"], "run_id_mismatch")
        with mock.patch.object(fbl.dex.cfg, "guard_v1_and_g1", return_value={"ok": True}):
            rb = fbl.execute_approved_tx("r1", "ap_ok", edits, playbook_id="pb_test",
                                         gate_fn=lambda: False, root=self.tmp)
        self.assertEqual(rb["status"], "ROLLED_BACK")
        self.assertEqual(self.mod.read_text("utf-8"), self.orig)
        self.assertEqual(rb["feedback"]["playbook"]["runs_fail"], 1)
        self.assertEqual(rb["feedback"]["impasse"]["recurrence_count"], 1)
        rep = fbl.execute_approved_tx("r1", "ap_ok", edits, root=self.tmp)
        self.assertEqual(rep["status"], "BLOCKED_APPROVAL_QUEUE")
        self.assertEqual(rep["reason"], "status=consumed")
        con = sqlite3.connect(str(self.tmp / "state/p4/brain.sqlite"))
        con.execute("INSERT INTO approval_queue VALUES('ap_ok2','r1',2,'edit','lib/a.py','r','rb','{}','approved','','','')")
        con.commit(); con.close()
        with mock.patch.object(fbl.dex.cfg, "guard_v1_and_g1", return_value={"ok": True}):
            ok = fbl.execute_approved_tx("r1", "ap_ok2", edits, playbook_id="pb_test",
                                         gate_fn=lambda: True, root=self.tmp)
        self.assertEqual(ok["status"], "COMMITTED")
        self.assertEqual(self.mod.read_text("utf-8"), "X = 2\n")
        self.assertEqual(ok["feedback"]["playbook"]["runs_ok"], 1)

    def test_self_model_tracks_30(self) -> None:
        rep = sm.build_self_model(root=ROOT)
        self.assertIn("feedback_loop", rep["subsystems"])
        self.assertGreaterEqual(len(rep["subsystems"]), 30)
        self.assertEqual(sum(1 for v in rep["subsystems"].values() if v), len(rep["subsystems"]))


def run_all() -> bool:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestP4FeedbackV2)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if run_all() else 1)
