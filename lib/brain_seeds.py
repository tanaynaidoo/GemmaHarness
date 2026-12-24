"""Declarative SQLite seed tables for GemmaHarness v2 Local Language Model."""
from __future__ import annotations

INTENT_SEEDS = [
    ("gap_audit", "Scan repo graph & SQLite memory to identify gaps, debt & missing playbooks.", ["gap","gaps","missing","blind spot","untested","orphan","debt","coverage","audit"], "low", 0, 80),
    ("review", "Critically review a module, proposal, diff or architecture against safety rules.", ["review","critique","check","verify","inspect","risk","safety","validate","seal"], "low", 0, 75),
    ("plan", "Emit a structured approval-gated Cycle v2 plan with concrete steps & rollback.", ["plan","roadmap","steps","design","spec","propose","strategy","architect"], "low", 0, 72),
    ("propose", "Suggest options & new development paths ranked by effort, risk & repo gaps.", ["suggest","options","path","paths","recommend","next","improve","idea"], "low", 0, 70),
    ("explain", "Trace how code, CLI commands or SQLite tables work using indexed symbols.", ["explain","how","why","trace","show","list","find","where","what"], "low", 0, 60),
    ("maintain_db", "Inspect, optimize, integrity-check & prune brain.sqlite.", ["db","sqlite","database","vacuum","maintain","integrity","brain","tables"], "low", 0, 78),
    ("fix", "Diagnose a bug or recurring impasse and prepare an approval-gated repair plan.", ["fix","repair","debug","broken","bug","error","fail","crash","impasse","patch"], "medium", 1, 85),
    ("develop", "Scaffold or extend a new GemmaHarness system/module/playbook (approval-gated).", ["build","create","add","implement","develop","scaffold","new","write","wire"], "medium", 1, 82),
    ("status", "Summarize Frozen G1, Cycle v1 seal, brain DB health & open impasses.", ["status","health","doctor","summary","report","state","ready"], "low", 0, 65),
]

LEXICON_SEEDS = [
    ("audit","gap_audit",2.2,"verb"),("gaps","gap_audit",2.5,"noun"),("gap","gap_audit",2.2,"noun"),
    ("untested","gap_audit",2.4,"adj"),("orphan","gap_audit",2.2,"adj"),("debt","gap_audit",2.0,"noun"),
    ("coverage","gap_audit",1.8,"noun"),("missing","gap_audit",1.8,"adj"),("blind","gap_audit",1.7,"adj"),
    ("critique","review",2.5,"verb"),("review","review",2.3,"verb"),("verify","review",2.0,"verb"),
    ("seal","review",2.2,"noun"),("safety","review",1.8,"noun"),("risk","review",1.8,"noun"),
    ("plan","plan",2.4,"verb"),("roadmap","plan",2.2,"noun"),("spec","plan",2.0,"noun"),
    ("architect","plan",2.0,"verb"),("design","plan",1.9,"verb"),("propose","propose",2.3,"verb"),
    ("suggest","propose",2.3,"verb"),("recommend","propose",2.1,"verb"),("paths","propose",2.0,"noun"),
    ("improve","propose",1.8,"verb"),("options","propose",1.9,"noun"),("explain","explain",2.4,"verb"),
    ("trace","explain",2.0,"verb"),("symbols","explain",1.9,"noun"),("database","maintain_db",2.5,"noun"),
    ("sqlite","maintain_db",2.6,"noun"),("db","maintain_db",2.1,"noun"),("vacuum","maintain_db",2.6,"verb"),
    ("maintain","maintain_db",2.3,"verb"),("integrity","maintain_db",2.1,"noun"),("brain","maintain_db",2.0,"noun"),
    ("fix","fix",2.5,"verb"),("repair","fix",2.4,"verb"),("debug","fix",2.2,"verb"),
    ("impasse","fix",2.3,"noun"),("broken","fix",2.1,"adj"),("patch","fix",2.2,"verb"),
    ("build","develop",2.4,"verb"),("create","develop",2.2,"verb"),("implement","develop",2.4,"verb"),
    ("develop","develop",2.2,"verb"),("scaffold","develop",2.4,"verb"),("playbook","develop",1.9,"noun"),
    ("playbooks","develop",1.9,"noun"),("status","status",2.3,"noun"),("health","status",2.1,"noun"),
    ("doctor","status",2.3,"noun"),("summary","status",1.9,"noun"),
]

ACTION_SEEDS = [
    ("scan_repo","Parse AST, imports, symbols & frozen tags into brain.sqlite.","read_only",{"writes_db":True,"writes_code":False},"none",25),
    ("seal_check","Verify Frozen G1 marker & Cycle v1 SHA-256 manifest.","read_only",{"writes_db":False,"writes_code":False},"none",10),
    ("gap_audit","Rank untested/large/orphan modules & recurring impasses.","read_only",{"writes_db":True,"writes_code":False},"none",20),
    ("ast_check","Compile-check all Python files without executing them.","read_only",{"writes_db":False,"writes_code":False},"none",20),
    ("db_maintain","Run PRAGMA integrity_check, optimize & VACUUM stats on brain.sqlite.","read_only",{"writes_db":True,"writes_code":False},"sqlite_backup",15),
    ("reflect_impasses","Group recurring impasses and propose missing playbooks.","read_only",{"writes_db":True,"writes_code":False},"none",10),
    ("run_tests","Run pytest/unittest script in subprocess and capture verdict.","read_only",{"writes_db":False,"writes_code":False},"none",45),
    ("patch_anchor","Unique anchor replacement in a non-frozen file.","gated_write",{"requires_approval":True,"forbid_g1":True,"forbid_v1":True},"restore_backup",15),
    ("create_module","Create new p4_* module + companion test file.","gated_write",{"requires_approval":True,"forbid_g1":True,"forbid_v1":True},"delete_new_file",15),
]

PLAYBOOK_SEEDS = [
    ("pb_gap_full","gap_audit","Full Repo & Impasse Gap Audit","Sync AST repo graph, check v1/G1 seals, rank capability gaps.",["seal_check","scan_repo","gap_audit","reflect_impasses"],["v1_seal_ok","ast_ok"],"low",0,0.90),
    ("pb_review_safe","review","Safety & Frozen Boundary Critique","Validate seal integrity, AST syntax and symbol coverage.",["seal_check","ast_check","scan_repo"],["v1_seal_ok","g1_ok"],"low",0,0.88),
    ("pb_db_maint","maintain_db","SQLite Brain Maintenance","Check integrity, optimize indexes, report row counts & bloat.",["db_maintain","reflect_impasses"],["integrity_ok"],"low",0,0.92),
    ("pb_status_all","status","System Health Snapshot","Check seals, brain DB stats, open impasses & top gaps.",["seal_check","db_maintain","reflect_impasses"],["v1_seal_ok"],"low",0,0.90),
    ("pb_plan_feat","plan","Design Gated p4 Feature Spec","Ground against repo graph & gaps, propose steps + tests + rollback.",["seal_check","scan_repo","gap_audit"],["human_approval"],"low",0,0.82),
    ("pb_propose_paths","propose","Rank Next Development Paths","Score open capability gaps & recurring impasses into 3 concrete paths.",["scan_repo","gap_audit","reflect_impasses"],["grounded_evidence"],"low",0,0.85),
    ("pb_explain_map","explain","Trace Symbol & Table Map","Query repo_symbols & playbooks to explain structure honestly.",["scan_repo"],["evidence_present"],"low",0,0.86),
    ("pb_fix_impasse","fix","Impasse Diagnosis & Gated Repair","Collect impasse evidence, draft minimal anchor patch, await approval.",["seal_check","reflect_impasses","patch_anchor","run_tests"],["v1_seal_ok","human_approval"],"medium",1,0.72),
    ("pb_dev_module","develop","Scaffold New p4 Module + Tests","Create new isolated p4_* module + test after explicit human approval.",["seal_check","create_module","ast_check","run_tests"],["v1_seal_ok","human_approval"],"medium",1,0.75),
]
