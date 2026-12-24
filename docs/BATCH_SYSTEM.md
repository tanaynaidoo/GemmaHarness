# GemmaHarness Batch System Reference

GemmaHarness runs deterministic, syntax-checked Python and workspace batches
offline using the `$$` directive language and single-line `$stage` commands.

## Entry Directives (`$$`)

- `$$batch` — Parse and execute a sequence of space-separated `$stage` steps.
- `$$refactor` / `$$refactorcode` — Apply AST-verified fixes to a target file
  and present a diff before saving. (Legacy typos `$$refractor` and
  `$$refractorcode` remain aliased for compatibility.)

## Stage Commands (33)

### File & Workspace Operations
- `$create <path> [[code]]` — Save a file after AST + `py_compile` checks.
- `$edit`, `$append`, `$clean`, `$clear`, `$ls`, `$tree`, `$cat`, `$head`,
  `$tail`, `$show`, `$find`, `$grep` — Inspect and modify workspace files.

### Execution, Verification & Diagnostics
- `$run <script>` — Execute a Python script with captured stdout/stderr and
  true exit code reporting (`rc=N`).
- `$check`, `$lint`, `$ast`, `$test`, `$bench`, `$deps`, `$diff`, `$env`,
  `$status`, `$fixtrace` — Static analysis, unit tests, benchmarks, dependency
  inspection, diffs, environment inspection, and traceback diagnosis.

### Batch Control & History
- `$batch`, `$setbatch`, `$history`, `$last`, `$help` — Configure and inspect
  batch execution history.
- `$snapshot`, `$restore`, `$undo`, `$redo` — Checkpoint and roll back edits.

## Environment Variables

- `GHARNESS_HOME` — Overrides the harness root directory (used for isolated
  Beta installs, Windows launchers, and VM tests).
- `GHARNESS_SCRIPT_TIMEOUT` — Per-script execution timeout in seconds
  (default: `60`).

## Non-Interactive Verification

Run the cross-platform harness anytime on Linux, Windows, or CI without a TTY:

```bash
python3 tools/verify_beta.py --fast
python3 tools/verify_beta.py --full
python3 tools/verify_beta.py --json
```

It validates CLI `--help`, SHA256 seals, idempotent `/demo` x2, `$$` batch
exit-code honesty, piped REPL EOF safety, read-only SQLite brain health,
path portability, and unit tests.
