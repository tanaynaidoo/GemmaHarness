"""Thin SQLite-first engine for state/p4/skills/recipes_repair.sqlite."""
from __future__ import annotations
import hashlib, json, re, sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import skill_registry as reg, engine_config as cfg

RECIPES_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS repair_recipes (
    recipe_id TEXT PRIMARY KEY, domain TEXT NOT NULL, title TEXT NOT NULL,
    error_pattern TEXT NOT NULL, root_cause TEXT NOT NULL, patch_strategy TEXT NOT NULL,
    action_code TEXT NOT NULL, pre_checks_json TEXT NOT NULL, post_checks_json TEXT NOT NULL,
    risk_level TEXT NOT NULL DEFAULT 'low', requires_approval INTEGER NOT NULL DEFAULT 1,
    impasse_fallback TEXT NOT NULL, source_ref TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0.80,
    uses_ok INTEGER NOT NULL DEFAULT 0, uses_fail INTEGER NOT NULL DEFAULT 0,
    verified INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS repair_fts USING fts5(
    recipe_id, domain, title, error_pattern, root_cause, patch_strategy,
    content='repair_recipes', content_rowid='rowid'
);
"""

def _now() -> str: return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def recipes_db_path(root: Path | None = None) -> Path: return reg.skills_dir(root) / "recipes_repair.sqlite"

def ensure_recipes_db(root: Path | None = None) -> Path:
    dp = recipes_db_path(root)
    with reg.open_rw(dp) as c:
        c.executescript(RECIPES_DDL)
        c.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version','1',?)", (_now(),))
        c.execute("INSERT OR REPLACE INTO meta VALUES ('domain','recipes_repair',?)", (_now(),))
    return dp

def _refresh_meta_and_reg(rp: Path) -> dict[str, Any]:
    dp, now = recipes_db_path(rp), _now()
    with reg.open_rw(dp) as c:
        c.execute("INSERT INTO repair_fts(repair_fts) VALUES('rebuild')")
        rows = c.execute("SELECT recipe_id,domain,title,error_pattern,patch_strategy,action_code,source_ref FROM repair_recipes ORDER BY recipe_id").fetchall()
        csha = hashlib.sha256(json.dumps([list(r) for r in rows], ensure_ascii=True).encode()).hexdigest()[:12]
        c.execute("INSERT OR REPLACE INTO meta VALUES ('content_sha12',?,?)", (csha, now))
        v1_n = sum(1 for r in rows if str(r["source_ref"]).startswith("harness_v1.sqlite:"))
    reg.register_db(
        "recipes_repair", "state/p4/skills/recipes_repair.sqlite", "repair_recipes",
        "Error-to-cause-to-verified-patch recipes + harness_v1 specialist_rules",
        ["error_diagnosis", "patch_recipes", "ast_repair", "safety_recovery", "timeout_recovery"],
        ["skill", "repair", "error", "debug", "ast", "sqlite", "runtime", "safety", "fix"],
        fts=("repair_fts", "repair_recipes", "recipe_id", "title", "patch_strategy"), root=rp,
    )
    return {"total": len(rows), "v1_imported": v1_n, "content_sha12": csha}

def upsert_recipes(rows: list[tuple], root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); ensure_recipes_db(rp); now = _now()
    with reg.open_rw(recipes_db_path(rp)) as c:
        for rid, dom, title, pat, cause, strat, act, pre, post, risk, appr, fb, sref, conf in rows:
            c.execute(
                "INSERT INTO repair_recipes (recipe_id,domain,title,error_pattern,root_cause,patch_strategy,"
                "action_code,pre_checks_json,post_checks_json,risk_level,requires_approval,impasse_fallback,"
                "source_ref,confidence,verified,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?) "
                "ON CONFLICT(recipe_id) DO UPDATE SET domain=excluded.domain,title=excluded.title,"
                "error_pattern=excluded.error_pattern,root_cause=excluded.root_cause,patch_strategy=excluded.patch_strategy,"
                "action_code=excluded.action_code,pre_checks_json=excluded.pre_checks_json,"
                "post_checks_json=excluded.post_checks_json,risk_level=excluded.risk_level,"
                "requires_approval=excluded.requires_approval,impasse_fallback=excluded.impasse_fallback,"
                "source_ref=excluded.source_ref,updated_at=excluded.updated_at",
                (rid, dom, title, pat, cause, strat, act, json.dumps(pre), json.dumps(post),
                 risk, int(appr), fb, sref, float(conf), now),
            )
    return _refresh_meta_and_reg(rp)

def import_v1_specialist_rules(root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); vp = rp / "db" / "harness_v1.sqlite"
    if not vp.is_file():
        ensure_recipes_db(rp); return _refresh_meta_and_reg(rp)
    rows = []
    with reg.open_ro(vp) as c:
        try: src = c.execute("SELECT id,rule_key,domain,pattern,action_code,action_summary FROM specialist_rules ORDER BY id").fetchall()
        except sqlite3.Error: src = []
        for r in src:
            rows.append((
                f"rcp_v1_{r['rule_key']}", str(r["domain"]),
                f"Legacy Rule: {r['rule_key'].replace('_', ' ').title()}", str(r["pattern"]),
                f"Matched legacy specialist_rule #{r['id']} ({r['rule_key']}).",
                str(r["action_summary"] or r["action_code"]), str(r["action_code"]),
                ["match pattern", "read-only preflight"], ["ast.parse", "verify output"],
                "low", 1, "Escalate if pattern matches outside expected context.",
                f"harness_v1.sqlite:specialist_rules#{r['id']}", 0.85,
            ))
    return upsert_recipes(rows, rp) if rows else _refresh_meta_and_reg(rp)

def match_regex_recipes(text: str, root: Path | None = None) -> list[dict[str, Any]]:
    dp = recipes_db_path(root)
    if not dp.is_file() or not text: return []
    with reg.open_ro(dp) as c:
        out = []
        for r in c.execute("SELECT * FROM repair_recipes ORDER BY confidence DESC").fetchall():
            try:
                if re.search(r["error_pattern"], text, re.IGNORECASE): out.append(dict(r))
            except re.error: continue
        return out
