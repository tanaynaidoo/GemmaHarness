"""Unit tests for modular SQLite skill registry & repair recipes bank."""
from __future__ import annotations
import sqlite3, sys, tempfile, unittest
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "lib"
if str(LIB) not in sys.path: sys.path.insert(0, str(LIB))

import skill_registry as reg, skill_recipes as rec

_SAMPLE = [
    ("rcp_sig_arg_mismatch", "python_call", "Signature Argument Mismatch",
     r"missing \d+ required positional argument", "Stale signature assumed.",
     "Probe live inspect.signature(fn) before calling.", "$probe_sig",
     ["inspect.signature"], ["unittest"], "low", 1, "Escalate callers.", "test", 0.92),
]

class TestSkillRegistryAndRecipes(unittest.TestCase):
    def _make_home(self, td: str) -> Path:
        rp = Path(td)
        for d in ("db", "state/p4"): (rp / d).mkdir(parents=True, exist_ok=True)
        vcon = sqlite3.connect(rp / "db" / "harness_v1.sqlite")
        vcon.execute("CREATE TABLE specialist_rules (id INT, rule_key TEXT, domain TEXT, pattern TEXT, action_code TEXT, action_summary TEXT)")
        vcon.execute("INSERT INTO specialist_rules VALUES (1,'missing_lib_path','runtime',\"No module named 'lib'\",'$ensure_sys_path','Insert root into sys.path')")
        vcon.execute("INSERT INTO specialist_rules VALUES (2,'syntax_warning_escape','ast','invalid escape sequence','$refract_raw_str','Convert to raw string')")
        vcon.commit(); vcon.close()
        bcon = sqlite3.connect(rp / "state" / "p4" / "brain.sqlite")
        bcon.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        bcon.commit(); bcon.close()
        return rp

    def test_idempotent_upsert_and_v1_import(self):
        with tempfile.TemporaryDirectory() as td:
            rp = self._make_home(td)
            reg.sync_core_dbs(rp)
            rec.upsert_recipes(_SAMPLE, rp)
            r1, r2 = rec.import_v1_specialist_rules(rp), rec.import_v1_specialist_rules(rp)
            self.assertEqual(r1["v1_imported"], 2)
            self.assertEqual(r1["total"], r2["total"])
            self.assertEqual(r1["content_sha12"], r2["content_sha12"])
            self.assertGreaterEqual(r1["total"], 3)

    def test_registry_routing_and_fts_search(self):
        with tempfile.TemporaryDirectory() as td:
            rp = self._make_home(td)
            reg.sync_core_dbs(rp); rec.upsert_recipes(_SAMPLE, rp)
            sel = reg.select_dbs_for_tags(["error", "repair"], rp)
            self.assertEqual([d["db_id"] for d in sel], ["recipes_repair"])
            hits = reg.search_skill_dbs("normalize_steps missing 1 required positional argument", tags=["repair"], root=rp)
            self.assertTrue(any(h["row_id"] == "rcp_sig_arg_mismatch" for h in hits), hits)
            self.assertEqual(reg.search_skill_dbs("zzzxqqqnonexistenttoken", tags=["repair"], root=rp), [])

    def test_regex_match_and_ro_enforcement(self):
        with tempfile.TemporaryDirectory() as td:
            rp = self._make_home(td)
            rec.import_v1_specialist_rules(rp)
            m = rec.match_regex_recipes("SyntaxWarning: invalid escape sequence '\\d'", rp)
            self.assertTrue(any(r["recipe_id"] == "rcp_v1_syntax_warning_escape" for r in m), m)
            with reg.open_ro(rec.recipes_db_path(rp)) as con:
                with self.assertRaises(sqlite3.OperationalError):
                    con.execute("DELETE FROM repair_recipes")

if __name__ == "__main__":
    unittest.main()
