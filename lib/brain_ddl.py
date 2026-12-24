"""SQLite schema DDL for GemmaHarness v2 brain.sqlite."""
DDL = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intents (
  intent TEXT PRIMARY KEY, description TEXT NOT NULL, triggers_json TEXT NOT NULL,
  default_risk TEXT NOT NULL, requires_approval INTEGER NOT NULL DEFAULT 0, priority INTEGER NOT NULL DEFAULT 50
);
CREATE TABLE IF NOT EXISTS lexicon (
  term TEXT PRIMARY KEY, intent TEXT NOT NULL, weight REAL NOT NULL DEFAULT 1.0, role TEXT NOT NULL DEFAULT 'keyword',
  FOREIGN KEY(intent) REFERENCES intents(intent) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS action_knowledge (
  action TEXT PRIMARY KEY, summary TEXT NOT NULL, safety_class TEXT NOT NULL,
  contract_json TEXT NOT NULL, rollback_rule TEXT NOT NULL, timeout_s INTEGER NOT NULL DEFAULT 30
);
CREATE TABLE IF NOT EXISTS playbooks (
  playbook_id TEXT PRIMARY KEY, intent TEXT NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL,
  steps_json TEXT NOT NULL, checks_json TEXT NOT NULL, risk_level TEXT NOT NULL,
  requires_approval INTEGER NOT NULL DEFAULT 1, prior_conf REAL NOT NULL DEFAULT 0.80,
  runs_ok INTEGER NOT NULL DEFAULT 0, runs_fail INTEGER NOT NULL DEFAULT 0,
  FOREIGN KEY(intent) REFERENCES intents(intent)
);
CREATE TABLE IF NOT EXISTS repo_symbols (
  rel_path TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL, line_no INTEGER NOT NULL,
  is_frozen INTEGER NOT NULL DEFAULT 0, has_doc INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
  PRIMARY KEY(rel_path, symbol, kind)
);
CREATE TABLE IF NOT EXISTS repo_files (
  rel_path TEXT PRIMARY KEY, lines INTEGER NOT NULL, syntax_ok INTEGER NOT NULL,
  is_frozen INTEGER NOT NULL DEFAULT 0, is_test INTEGER NOT NULL DEFAULT 0,
  imports_json TEXT NOT NULL, has_doc INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS thoughts (
  thought_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, engine TEXT NOT NULL,
  prompt TEXT NOT NULL, parsed_intent TEXT NOT NULL, confidence REAL NOT NULL,
  status TEXT NOT NULL, packet_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS impasse_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, signature TEXT NOT NULL UNIQUE, stage TEXT NOT NULL,
  error_class TEXT NOT NULL, target TEXT NOT NULL, evidence TEXT NOT NULL,
  attempted_playbook TEXT NOT NULL, confidence_after REAL NOT NULL,
  proposed_system TEXT NOT NULL, recurrence_count INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'open', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS capability_gaps (
  gap_key TEXT PRIMARY KEY, category TEXT NOT NULL, severity TEXT NOT NULL,
  evidence TEXT NOT NULL, suggested_build TEXT NOT NULL, score REAL NOT NULL DEFAULT 0.5,
  status TEXT NOT NULL DEFAULT 'proposed', updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, playbook_id TEXT NOT NULL,
  outcome TEXT NOT NULL, delta REAL NOT NULL, note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cycle_runs (
  run_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, goal TEXT NOT NULL, mode TEXT NOT NULL,
  status TEXT NOT NULL, confidence REAL NOT NULL, summary_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cycle_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, seq INTEGER NOT NULL,
  action TEXT NOT NULL, target TEXT NOT NULL, status TEXT NOT NULL,
  confidence_after REAL NOT NULL, detail_json TEXT NOT NULL,
  FOREIGN KEY(run_id) REFERENCES cycle_runs(run_id) ON DELETE CASCADE
);
"""
