# Contributing to GemmaHarness

Thank you for helping build **GemmaHarness** — a pure-offline Python coding harness.

## Before You Start

1. Read [`docs/CYCLE_MANUAL.md`](docs/CYCLE_MANUAL.md) and [`docs/BATCH_MANUAL.md`](docs/BATCH_MANUAL.md).
2. Keep changes **pure Python stdlib** — no third-party pip packages and no external API calls.
3. Do not commit local runtime databases (`state/**/*.sqlite*`), backups (`backups/`), or `__pycache__/`.

## High-Priority Areas

- Unify `config/core_manifest.json` and `config/engine_manifest.json` inside `lib/cycle_exec.py` preflight.
- Add sandboxed patch-apply + test-verify executors behind `/cycle v2 approve <id>`.
- Add `tempfile` isolation to older SQLite unit tests and speed up `feedback_v2` fixtures.
- Cross-platform CLI testing on Linux, macOS, and Windows.

## Local Verification

Run these before opening a pull request:

```bash
python3 tests/test_cycle_router.py
python3 tests/test_foundation.py
python3 tools/verify_beta.py --fast
```

## Patch Hygiene

- Back up before mutating sealed files and re-seal `config/engine_manifest.json` when changing sealed modules.
- Leave Frozen G1 in `bin/gharness.py` (lines 200-1131) untouched.
- Keep pull requests focused and include a short test summary.

## License

By contributing, you agree your contributions are licensed under **GNU GPLv3 (`GPL-3.0-or-later`)**.
