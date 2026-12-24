"""SHA-12 versioned error_kb & coding_patterns."""
from __future__ import annotations
import hashlib, json
from pathlib import Path
import brain_db as db, engine_config as cfg
from error_sigs import ERROR_SIGNATURES

ERR_DDL = """CREATE TABLE IF NOT EXISTS error_signatures (
 error_class TEXT PRIMARY KEY, severity TEXT NOT NULL, regex_patterns_json TEXT NOT NULL,
 root_cause_template TEXT NOT NULL, howto_id TEXT NOT NULL, default_recovery_action TEXT NOT NULL,
 alt_strategy TEXT NOT NULL, proposed_system TEXT NOT NULL, retryable INTEGER NOT NULL DEFAULT 1,
 base_conf_penalty REAL NOT NULL DEFAULT 0.15);
CREATE TABLE IF NOT EXISTS coding_patterns (
 pattern_id TEXT PRIMARY KEY, category TEXT NOT NULL, title TEXT NOT NULL, when_to_use TEXT NOT NULL,
 contract_json TEXT NOT NULL, anti_patterns_json TEXT NOT NULL, verify_rule TEXT NOT NULL, risk_level TEXT NOT NULL);"""

CODING_PATTERNS = [
    ("atomic_write","safety","Atomic File Write","State JSON, manifests, patches.",{"steps":["tmp","fsync","os.replace"],"requires_backup":True},["direct open('w')"],"valid & non-zero","low"),
    ("bounded_retry","orchestration","Bounded Non-Repeating Retry","Retryable Cycle 2.0 step failure.",{"max_retries":2,"must_switch_strategy":True,"record_tried_set":True},["infinite loop","repeat same cmd"],"unique tried <= max+1","low"),
    ("anchor_patch_single","editing","Single Unique Anchor Patch","Surgical edits on non-frozen Python.",{"require_count":1,"verify_ast_after":True,"forbid_g1":True},["blind line replace"],"count==1 & ast ok","medium"),
    ("sqlite_wal_tx","database","SQLite WAL + Context Tx","Access state/p4/brain.sqlite safely.",{"journal_mode":"WAL","busy_timeout_ms":5000,"foreign_keys":True},["unclosed conn","raw SQL concat"],"quick_check ok & ? params","low"),
    ("read_only_preflight","safety","Read-Only Preflight Gate","Before multi-step cycles or mutations.",{"check_g1":True,"check_v1_seal":True,"dry_run_first":True},["mutate before baseline check"],"guard_v1_and_g1 ok","low"),
    ("ast_verify_gate","verification","AST + py_compile Gate","After writing any Python file.",{"run_ast_parse":True,"run_py_compile":True},["ship unparsed code"],"ast & py_compile pass","low"),
    ("subprocess_split_15s","runtime","Split Under 15s","Tests/scans via $run.",{"target_max_s":6,"hard_cap_s":15,"in_process_reads":True},["bundle 3+ suites"],"each $run < 6s","low"),
    ("frozen_g1_guard","safety","Frozen G1 Protection","Prompt/target mentions gharness.py or G1.",{"allow_g1_edit":False,"check_marker_sha12":True},["edit G1 marker block"],"marker sha12 matches","critical"),
    ("seal_manifest_check","safety","Cycle v1 Seal Verification","Before/after orchestration changes.",{"verify_all_manifest_files":True,"forbid_p3_edits":True},["edit frozen p3_* files"],"verify_v1_seal ok","critical"),
    ("idempotent_seed","database","Idempotent DDL & Seeds","Evolving brain.sqlite tables/seeds.",{"ddl":"CREATE TABLE IF NOT EXISTS","seed":"INSERT OR REPLACE"},["DROP TABLE on startup"],"re-run counts equal","low"),
    ("impasse_escalate","orchestration","Impasse Escalation","Retries exhausted/non-retryable.",{"log_impasse":True,"gap_at":2,"no_fake_pass":True},["swallow error","fake PASS"],"impasse logged","low"),
    ("doc_contract","quality","Docstring & Explicit Contract","New p4_* modules & capability hubs.",{"module_docstring":True,"typed_signatures":True,"return_engine_field":True},["untyped black-box"],"has_doc==1 & trace","low"),
]

_READY_CACHE: dict[str, str] = {}

def error_kb_sha12() -> str:
    blob = json.dumps({"s": ERROR_SIGNATURES, "p": CODING_PATTERNS}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]

def ensure_error_kb(root: Path | None = None) -> dict[str, object]:
    rp = cfg.repo_root(root)
    dbp = cfg.brain_db_path(rp)
    key = str(dbp)
    want = error_kb_sha12()
    if _READY_CACHE.get(key) == want and dbp.is_file():
        return {"error_signatures":len(ERROR_SIGNATURES),"coding_patterns":len(CODING_PATTERNS),"sha12":want,"refreshed":False}
    if dbp.is_file():
        with db.connect(rp) as con:
            t = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "error_signatures" in t and "coding_patterns" in t and "meta" in t:
                m = con.execute("SELECT value FROM meta WHERE key='error_kb_sha12'").fetchone()
                ec = int(con.execute("SELECT COUNT(*) FROM error_signatures").fetchone()[0])
                pc = int(con.execute("SELECT COUNT(*) FROM coding_patterns").fetchone()[0])
                if m and m[0] == want and ec == len(ERROR_SIGNATURES) and pc == len(CODING_PATTERNS):
                    _READY_CACHE[key] = want
                    return {"error_signatures":ec,"coding_patterns":pc,"sha12":want,"refreshed":False}
    r=init_error_kb(rp); r["refreshed"]=True; return r

def init_error_kb(root: Path | None = None) -> dict[str, object]:
    rp = cfg.repo_root(root); db.init_db(rp); want = error_kb_sha12()
    with db.connect(rp) as con:
        con.executescript(ERR_DDL)
        for r in ERROR_SIGNATURES:
            con.execute("INSERT OR REPLACE INTO error_signatures VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (r[0],r[1],json.dumps(r[2]),r[3],r[4],r[5],r[6],r[7],int(r[8]),float(r[9])))
        for r in CODING_PATTERNS:
            con.execute("INSERT OR REPLACE INTO coding_patterns VALUES (?,?,?,?,?,?,?,?)",
                        (r[0],r[1],r[2],r[3],json.dumps(r[4]),json.dumps(r[5]),r[6],r[7]))
        con.execute("INSERT OR REPLACE INTO meta(key,value,updated_at) VALUES ('error_kb_sha12',?,?)", (want, db.utc_now()))
        ec = int(con.execute("SELECT COUNT(*) FROM error_signatures").fetchone()[0])
        pc = int(con.execute("SELECT COUNT(*) FROM coding_patterns").fetchone()[0])
    _READY_CACHE[str(cfg.brain_db_path(rp))] = want
    return {"error_signatures": ec, "coding_patterns": pc, "sha12": want}
