"""Subjects & topics taxonomy for GemmaHarness v2."""
from __future__ import annotations

SUBJECTS = [
    ("python_core", "Python Core & AST", "coding", "Python 3.14 syntax, AST inspection, safe imports, typing.", 80),
    ("sqlite_brain", "SQLite Intelligence DB", "data", "WAL mode, schemas, migrations, indexes, VACUUM, integrity.", 90),
    ("testing_qa", "Testing & Verification", "qa", "Unit tests, fake-HOME sandboxes, regression suites.", 88),
    ("safety_guards", "Frozen Boundaries & Safety", "safety", "Frozen G1, Cycle v1 SHA-256 seal, backups, rollbacks.", 95),
    ("cli_repl_ux", "CLI & REPL UX", "ux", "argparse, slash commands, approval gates, exit codes.", 82),
    ("nlp_parsing", "Local Parsing LLM", "intelligence", "Tokens, lexicon weights, negation, multi-intent, confidence.", 92),
    ("cycle_orchestration", "Cycle v2 Orchestration", "orchestration", "Multi-cycle state, retries, impasse logs, recovery plans.", 90),
    ("code_quality", "Code Quality & Debt", "maintenance", "Lint, orphan detection, complexity splitting, docstrings.", 78),
]

TOPICS = [
    ("ast_safe_patching", "python_core", "AST-Safe Code Patching", "Parse before write; unique anchor replace.", ["ast","patch","anchor","syntax","parse"], ["Never write unparsed code", "Verify unique match count == 1"]),
    ("module_decomposition", "code_quality", "Module Decomposition", "Split files >350 lines into focused cohesive units.", ["split","refactor","large","modular","lines"], ["Preserve public imports"]),
    ("docstring_contracts", "code_quality", "Docstrings & Contracts", "Explicit input/output/error contracts for every module.", ["docstring","contract","schema","types"], ["Match real runtime dict keys"]),
    ("wal_and_vacuum", "sqlite_brain", "WAL Mode & VACUUM", "Enable WAL, foreign_keys, optimize, periodic VACUUM.", ["sqlite","wal","vacuum","optimize","integrity"], ["VACUUM needs separate non-tx conn"]),
    ("schema_migrations", "sqlite_brain", "Idempotent Schema Migrations", "Use CREATE TABLE IF NOT EXISTS + INSERT OR IGNORE.", ["migration","schema","table","alter","ddl"], ["Never drop user tables silently"]),
    ("feedback_learning", "sqlite_brain", "Auditable Feedback Weights", "Update prior_conf deterministically from pass/fail logs.", ["feedback","weight","prior","learn","counter"], ["Clamp confidence to 0.10..0.99"]),
    ("fake_home_sandbox", "testing_qa", "Fake-HOME Sandbox Testing", "Isolate tests with TemporaryDirectory + env HOME.", ["sandbox","tempfile","mock","home","isolated"], ["Never mutate live state in unit tests"]),
    ("subprocess_timeouts", "testing_qa", "Subprocess Timeout Budgets", "Keep each check well under 15s $run cap.", ["timeout","subprocess","rc=124","slow","budget"], ["Split heavy checks into separate runs"]),
    ("frozen_boundaries", "safety_guards", "Frozen G1 & v1 Seal Guards", "Hash G1 markers and Cycle v1 manifest before writes.", ["frozen","g1","seal","manifest","sha256","guard"], ["Never edit sealed p3_* files"]),
    ("approval_gated_writes", "safety_guards", "Approval-Gated Mutations", "Require explicit human approval before any disk write.", ["approval","gate","write","mutate","confirm"], ["No autonomous edits"]),
    ("rollback_strategies", "safety_guards", "Atomic Backups & Rollback", "Backup before edit; restore automatically on AST/test fail.", ["rollback","backup","restore","revert","atomic"], ["Verify restored file hash"]),
    ("argparse_subcommands", "cli_repl_ux", "Argparse CLI Routing", "Check both choices list AND EXTRA_ACTIONS dispatch.", ["argparse","choices","extra_actions","cli","subcommand"], ["Adding to choices alone isn't enough"]),
    ("repl_command_routing", "cli_repl_ux", "REPL Slash Command Routing", "Route /v2 inside gemini> without touching Frozen G1.", ["repl","slash","gemini","dispatch","route"], ["Avoid rglob over huge dirs"]),
    ("structured_reports", "cli_repl_ux", "Honest Structured Reports", "Always report engine ID, real keys, conf & failures.", ["report","json","verdict","honest","output"], ["Never label rules as LLM magic"]),
    ("token_dedupe_stem", "nlp_parsing", "Token Span Deduplication", "Prevent playbook+playbooks double-scoring.", ["dedupe","stem","token","lexicon","overlap"], ["Prefer longest matched span"]),
    ("negation_multi_intent", "nlp_parsing", "Negation & Multi-Intent", "Detect don't/skip/without; split primary vs secondary.", ["negation","multi","intent","constraint","skip"], ["Guard negations before scoring"]),
    ("confidence_calibration", "nlp_parsing", "Confidence Calibration", "Calibrate 0..0.96 from score + runner-up margin.", ["confidence","margin","ambiguous","calibrated"], ["Never claim 1.00 from keywords"]),
    ("impasse_recurrence", "cycle_orchestration", "Impasse Recurrence Escalation", "Track signature counts; auto-propose gap at >=2x.", ["impasse","recurrence","escalate","signature","retry"], ["Always include root-cause evidence"]),
    ("error_classification", "cycle_orchestration", "Deterministic Error Classes", "Classify timeout, AST, seal, missing_file, no_match.", ["error","class","classify","diagnose","fail"], ["Keep classes stable for grouping"]),
    ("orphan_coverage_gaps", "code_quality", "Orphan & Coverage Gap Audit", "Cross-reference imports across bin/lib/tests.", ["orphan","untested","coverage","gap","audit"], ["Respect human dismissed/built status"]),
]
