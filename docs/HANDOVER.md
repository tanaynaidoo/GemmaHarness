# GemmaHarness Beta — Complete Handover Document

**Date:** 2026-12-24  
**Version:** `0.5.0-beta.1`  
**Author / Owner:** Tanay D Naidoo (`tanaynaidoo@gmail.com`) — Lite Agent Labs  
**License:** GNU GPLv3 (`GPL-3.0-or-later`, verbatim `LICENSE` `35,129B` + `COPYRIGHT.md`)  
**Public Repository:** https://github.com/tanaynaidoo/GemmaHarness  
**Git Remote:** `git@github.com:tanaynaidoo/GemmaHarness.git` (SSH configured on `void-live`)

---

## 1. Executive Summary

GemmaHarness is a **pure offline, deterministic Python coding harness** (`engine_id="gemma_sqlite_llm_v1"`, stdlib + SQLite only, zero external LLM APIs, zero third-party `pip` dependencies).

Phase 5 completed and pushed the clean **Beta 0.5.0** release to GitHub:
- **`3d11e18`** — `Release GemmaHarness Beta 0.5.0: Cycle v2, $$ Batch IDE, Windows launchers & docs` (`231` files, `1.44 MB`, `0` secrets, `0` DBs/WAL/SHM/backups/logs leaked).
- **`5fada0b`** — `Add GNU GPLv3 LICENSE` (`35,129B` verbatim GPL-3.0 text).
- **`docs/HANDOVER.md` + CI update** — Node 24 Actions (`checkout@v7`, `setup-python@v7`), `fail-fast: false`, `PYTHONUTF8=1`, and this complete handover.

---

## 2. Repositories & Local Artifacts

| Path | Role | Status |
| --- | --- | --- |
| `~/GemmaHarnessBeta` | **Active public release repo** (tracked by GitHub `origin/main`) | Clean, committed, pushed |
| `~/Gemini/harness` | Original Phase 1–5 dev/source harness | Untouched reference (`p4_seal=42/42`, `g1=ccd4b290d02b`) |
| `~/_p5_c0_full.json` | Preserved Phase 5 snapshot (`88,536B`) | Kept intact |
| `~/Desktop/CYCLE_UI_HANDOVER.md` | Earlier Cycle UI handover (`15,192B`) | Kept intact |
| `~/Desktop/GEMMAHARNESS_BETA_HANDOVER.md` | Desktop mirror of this document | Active handover |
| `~/gh_login_push.py` | Optional secret-free local GitHub push helper (outside repo) | Delete anytime after SSH confirmed |

### Hard Guardrails
1. **NEVER mutate Frozen G1** (`bin/gharness.py` lines 200–1131). The `/cycle v2` router hook (`# CYCLE_V2_ROUTE`) lives cleanly outside Frozen G1 (around line 1411).
2. **Keep `~/Gemini/harness` untouched** unless verifying a parity bug.
3. **Never commit runtime state or secrets.** `.gitignore` strictly excludes: `state/`, `data/`, `backups/`, `logs/`, `observations/`, `self_runs/`, `memory/`, `ui_drafts/`, `instances/`, `cache/`, `chats/`, `TokenHistory/`, `archive/`, `db/`, `notes/`, `reports/`, `sandbox/`, `*.sqlite*`, `*.db*`, `*.g12_*`, `*.bak`, `*.tmp`, `*.log`, `*.pyc`, `__pycache__/`, `UI_FREEZE_HANDOVER.md`, `_b*.py`, `_p5_*.py`.
4. **Git identity** is set **repo-locally** only inside `~/GemmaHarnessBeta/.git`.
5. **Security note:** Rotate the GitHub account password that was pasted into chat during Phase 5 troubleshooting (SSH push is now active, so tokens/passwords are no longer needed for `git push`).

---

## 3. Architecture & Dev→Beta Module Map

| Dev (`~/Gemini/harness`) | Beta (`~/GemmaHarnessBeta`) | Purpose |
| --- | --- | --- |
| `p4_cycle_engine.py` | `cycle_engine.py` | Executes Cycle v2 DAG steps with `(ok, msg, out)` 3-tuple contract |
| `p4_cycle_exec.py` | `cycle_exec.py` | Preflight + guarded step runner (`core_manifest.json`) |
| `p5_cycle_ui.py` | `cycle_ui.py` | Box-drawing renderer + `self_check(out, width)` |
| `p5_cycle_router.py` | `cycle_router.py` | 18 `/cycle v2` commands (`left_p45=none`, 968L) |
| `p4_approval_queue.py` | `approval_queue.py` | Approval-gated pause/resume queue |
| `p4_error_diagnoser.py` | `error_diagnoser.py` | Error classification + `feedback_loop.record_impasse` |
| `p4_feedback_loop.py` | `feedback_loop.py` | Recurrence tracking, gap escalation, weights |
| `p4_brain_db.py` | `brain_db.py` | Offline SQLite brain (how-tos & error signatures) |
| `p4_dag.py` | `dag.py` | DAG ordering & cycle detection |
| `p4_reports.py` | `reports.py` | Audit/cycle report generation |
| `p4_planner.py` | `planner.py` | Goal → step plan synthesis |
| `g36_script_ide.py` | `batch_ide.py` | `$$` Batch IDE (33 `$` directives) |
| `g28_dollar_directives.py` | `dollar_directives.py` | `$append $clean $create $edit $undo` |
| `g28_dbracket_v35.py` | `dbracket_parser.py` | `[[...]]` inline script block parser |
| `phase4_manifest.json` | `engine_manifest.json` | Engine SHA-256 seal (`42/42`) |
| `cycle_v1_manifest.json` | `core_manifest.json` | Core SHA-256 seal (`18/18`) |

---

## 4. Verified Subsystems

### Cycle v2 (`/cycle v2`)
- **Router:** `lib/cycle_router.py` (hooked into `bin/gharness.py` with `# CYCLE_V2_ROUTE`, zero `p4_`/`p5_` leftovers).
- **Commands (18):** `guide`/`docs`/`howto`, `diag`, `probe`, `selftest`, `run <goal> [--auto] [--save]`, `approve <id> [note]`, `deny <id> [note]`, `resume <run_id>`, plus status/queue/report subcommands.
- **Engine Contract:** `ok, msg, out = ex(step, strat, {"root": ...})` (must return **3-tuple** `(bool, str, dict)`).
- **States:** `PASS`, `AWAITING_APPROVAL`, `IMPASSE`, `PARTIAL`, `BLOCKED_PREFLIGHT`, `BLOCKED_DAG_CYCLE`.
- **Verified Live in Beta:**
  - `/cycle v2 diag` → **10/10 OK** (legacy `phase3_manifest.json` skipped when `engine_manifest.json` exists).
  - `/cycle v2 run audit --auto` → **PASS** (`confidence=0.88`).
  - `/cycle v2 selftest` → **2/2 PASS**.
  - `tests/test_cycle_router.py` → **PASS (`16 cmds`, ~8.6s)**.

### `$$` Batch IDE
- **33 Directives:** `$append $ast $batch $bench $cat $check $clean $clear $create $deps $diff $edit $env $find $fixtrace $grep $head $help $history $last $lint $ls $redo $restore $run $setbatch $show $snapshot $status $tail $test $tree $undo`.
- **Single-line hygiene:** Space-separated, no `;;`, no `$$$`, no newlines; keep pasted payloads under ~6 KB to avoid terminal paste drops.

### Windows Support
- **Launchers:** `gharness.cmd` (CMD), `gharness.ps1` (PowerShell), `bin/gharness_win.py` (cross-platform Python entry point).
- **Shims in `bin/gharness_win.py`** (no Frozen G1 edits): UTF-8 I/O, Windows VT ANSI (`ENABLE_VIRTUAL_TERMINAL_PROCESSING`), pure-Python `termios`, `tty`, `readline`, and `msvcrt.kbhit()`-backed `select.select` wrapper for console stdin (prevents `WinError 10038`).
- **Guide:** `docs/WINDOWS_GUIDE.md`.

### Documentation Set
- `README.md` (`5,196B`) — public GitHub landing page, quick start (Linux/macOS + Windows), feature matrix, "Where We Need the Most Help".
- `CONTRIBUTING.md` (`1,376B`) — contributor workflow.
- `docs/CYCLE_MANUAL.md` (`3,593B`) — Cycle v2 reference.
- `docs/BATCH_MANUAL.md` (`1,727B`) — `$$` Batch IDE reference.
- `docs/WINDOWS_GUIDE.md` (`2,930B`) — Windows 10/11 setup & troubleshooting.
- `docs/HANDOVER.md` — this document.

---

## 5. Verification & GitHub Actions CI Status

### Local (`~/GemmaHarnessBeta`)
`python3 tools/verify_beta.py --fast` → **7/8 checks passed** (`11.67s`):
- `[PASS]` `cli_help` (`gharness_win.py:rc=0`, `gharness.py:rc=0`)
- `[PASS]` `seals` (`core=18/18`, `engine=42/42`)
- `[PASS]` `demo_x2` (`c42=True ref=True dbg=False left=0`)
- `[PASS]` `batch_pipe` (`ok_rc=0 fail_rc=3 t=tuple`)
- `[PASS]` `repl_eof` (`rc=0 tb=False`)
- `[PASS]` `paths` (`unsealed=0 sealed_g1=7`)
- `[PASS]` `tests` (`pass=6 fail=0 to=0` — `test_foundation.py` runs as script, fixed in B50)
- `[FAIL]` `brain_ro` (`sigs=16 bad_ht=5 leg_tbl=0`) — **local dev DB only** (`state/p4/brain.sqlite` is gitignored; rows 149/150/151/152/159 point to legacy `ht_g1_guard`, `ht_v1_seal_check`, `ht_ast_verify`, `ht_import_fix`, `ht_repo_scan`; `lib/brain_db.py` has **0** refs to those IDs; fresh CI clones return `ok=True`).

### GitHub Actions (First Push `5fada0b`)
- `verify (ubuntu-latest, 3.12)` → **PASS** (Node 20 deprecation warning only).
- `verify (ubuntu-latest, 3.13)` → **PASS** (Node 20 deprecation warning only).
- `verify (windows-latest, 3.12)` → **FAIL (exit code 1)** — exact step log not yet pasted; likely Windows path/encoding/SQLite URI/subprocess behavior in `tools/verify_beta.py`.
- `verify (windows-latest, 3.13)` → Canceled due to default `fail-fast: true`.

**CI Fixes Prepared (Batch 56):** Upgraded `.github/workflows/ci.yml` to `actions/checkout@v7` + `actions/setup-python@v7` (native Node 24, clears all 4 warnings), added `fail-fast: false`, and enabled `PYTHONUTF8='1'` + `python -X utf8`.

---

## 6. Exact Phase 6 Priorities (Open Work)

1. **Fix `verify (windows-latest, 3.12 & 3.13)`:** Paste the red step traceback from the GitHub Actions run (`verify (windows-latest, 3.12)`) and patch the exact root cause in `tools/verify_beta.py` or `lib/` (common suspects scanned in Batch 56: `sqlite3` `file:` URI backslashes, `encoding="utf-8"` on `subprocess.run`, `/` vs `\` manifest paths).
2. **Repair or re-seed local dev `state/p4/brain.sqlite`:** Clean up the 5 stale `error_signatures.howto_id` rows (`149, 150, 151, 152, 159`) so local `verify_beta.py --fast` hits **8/8 PASS**.
3. **Real Cycle v2 write workflows:** Extend `/cycle v2 run` beyond read-only audit steps into approval-gated edit → test → rollback tasks.
4. **Test isolation & speed:** Move remaining older SQLite tests onto temporary directories and optionally trim `test_cycle_router.py` runtime (`~8.6s`).
5. **Dual-manifest consolidation:** Cleanly unify `core_manifest.json` (`18/18`) and `engine_manifest.json` (`42/42`), and retire legacy `config/phase3_manifest.json` (`1,920B`).
6. **Packaging:** Verify `pip install -e .` / `pipx` wheel layout from `pyproject.toml` (`0.5.0-beta.1`) on Linux, macOS, and Windows.

---

## 7. Quick Start for Next Session / Contributor

```bash
cd ~/GemmaHarnessBeta
git status && git log -3 --oneline
python3 tools/verify_beta.py --fast
```

Windows:

```powershell
py -3 -X utf8 tools\verify_beta.py --fast
.\gharness.ps1
```

Commit & push handover/CI updates once reviewed:

```bash
cd ~/GemmaHarnessBeta
git add .github/workflows/ci.yml docs/HANDOVER.md README.md
git commit -m "Upgrade CI to Node 24 actions, enable Windows UTF-8, add Beta handover"
git push
```
