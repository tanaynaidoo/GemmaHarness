# GemmaHarness Architecture

Canonical project name: **GemmaHarness** (`GemmaHarnessBeta` folder, `geminibeta` command).

## Layout
- `bin/` — CLI entrypoints (`gharness.py`, `gharness_win.py`, `harness_cli.py`, `task_planner.py`, `interactive_cli_probe.py`).
- `lib/` — Clean, unprefixed core modules (batch engine, SQLite brain/KB, cycle runtime, AST repairs, UI renderers).
- `config/` — Sealed manifests (`core_manifest.json`, `engine_manifest.json`).
- `tests/` — Unittest and verification suites.
- `tools/` — Non-interactive harness (`verify_beta.py`).
- `state/` — Isolated runtime state (`ide_state.json`, `settings.json`, `brain.sqlite`, gitignored).

## Key Renamed Modules
- `p4_error_diagnoser.py` -> `error_diagnoser.py`
- `p4_feedback_loop.py` -> `feedback_loop.py`
- `p4_cycle_v2.py` -> `cycle_runtime.py`
- `p4_cycle_v2_ui.py` -> `cycle_engine_ui.py`
- `p5_cycle_ui.py` -> `cycle_ui.py`
- `p3_session_store.py` -> `cycle_session_store.py`
- `g36_script_ide.py` -> `batch_ide.py`
- `g37_batch_orchestrator.py` -> `batch_orchestrator.py`

Full backup of pre-rename tree preserved at `backups/pre_arch_rename/`.
