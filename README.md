# GemmaHarness (Beta)

**A pure offline, deterministic Python coding harness** — zero external LLM APIs, zero third-party `pip` dependencies, backed by SQLite and sealed manifest integrity checks.

![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)
![Python: 3.10+](https://img.shields.io/badge/Python-3.10%2B-green.svg)
![Platform: Linux | macOS | Windows](https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey.svg)
![Dependencies: None](https://img.shields.io/badge/Dependencies-Stdlib%20Only-brightgreen.svg)

---

## Why GemmaHarness?

Modern AI coding tools often require cloud keys, paid subscriptions, and opaque black-box loops. **GemmaHarness** explores the opposite end of the spectrum:

- **100% Offline & Local:** Runs completely on your machine using Python's standard library + SQLite.
- **Deterministic & Auditable:** SHA-256 manifest seals verify critical core files before guarded execution runs.
- **Approval-Gated Safety:** Risky steps pause at `AWAITING_APPROVAL` until you explicitly approve or deny them.
- **Cross-Platform:** First-class launchers for **Linux / macOS** (`./gharness`) and **Windows** (`gharness.cmd`, `gharness.ps1`, `bin/gharness_win.py`).

> **Status:** `0.5.0-beta.1` — Core harness, `/cycle v2` engine & router, and `$$` Batch IDE are working and actively seeking community feedback and testing.

---

## Quick Start

### Linux / macOS

```bash
git clone https://github.com/tanaynaidoo/GemmaHarness.git
cd GemmaHarness
./gharness --help
./gharness
```

### Windows (CMD / PowerShell)

```bat
git clone https://github.com/tanaynaidoo/GemmaHarness.git
cd GemmaHarness
gharness.cmd
```

PowerShell: `.\gharness.ps1` — see the full **[Windows Setup Guide](docs/WINDOWS_GUIDE.md)** for details and troubleshooting.

### Try Inside the REPL

```text
/cycle v2 guide
/cycle v2 diag
/cycle v2 run audit --auto
/cycle v2 selftest
$$ $help
```

---

## Key Features

| Subsystem | Entry Point | What It Does |
| --- | --- | --- |
| **Core CLI & REPL** | `bin/gharness.py` / `bin/gharness_win.py` | Frozen G1 core loop, session history, Windows VT/UTF-8/`msvcrt` shims |
| **Cycle v2 Engine** | `lib/cycle_engine.py`, `lib/cycle_router.py` | 18 `/cycle v2` commands: DAG planning, SHA-256 preflight, approval queue, impasse recovery, audit reports |
| **`$$` Batch IDE** | `lib/batch_ide.py` | 33 `$` directives (`$create`, `$edit`, `$run`, `$test`, `$lint`, `$undo`, `$snapshot`, etc.) for scripted multi-stage workflows |
| **SQLite Brain** | `lib/brain_db.py`, `lib/feedback_loop.py` | Offline error-signature memory, how-to playbooks, recurrence tracking, feedback weighting |
| **Verification & CI** | `tools/verify_beta.py`, `.github/workflows/ci.yml` | Non-interactive test harness run across Ubuntu & Windows (Python 3.12 / 3.13) |

---

## Documentation

- **[Cycle v2 Manual](docs/CYCLE_MANUAL.md)** — Complete `/cycle v2` command reference, states, approval gates, and reports.
- **[`$$` Batch IDE Manual](docs/BATCH_MANUAL.md)** — All 33 `$` directives, syntax rules, and safe scripting patterns.
- **[Windows Setup Guide](docs/WINDOWS_GUIDE.md)** — Step-by-step Windows 10/11 setup (`gharness.cmd`, `gharness.ps1`, shims, troubleshooting).
- **[Architecture](docs/ARCHITECTURE.md)** — Module layout and design overview.
- **[Handover Document](docs/HANDOVER.md)** — Full Beta status, architecture map, CI notes, and Phase 6 roadmap.
- **[Contributing](CONTRIBUTING.md)** — How to test, report bugs, and open focused pull requests.

---

## Repository Structure

```text
bin/                 CLI entrypoints (gharness.py, gharness_win.py)
lib/                 Core modules (cycle_router, cycle_engine, batch_ide, brain_db, ...)
config/              SHA-256 manifests and session/engine configs
docs/                User manuals, architecture, and Windows guide
tests/               Unit and integration test suites
tools/               Non-interactive Beta verification harness
gharness             Linux / macOS launcher
gharness.cmd         Windows Command Prompt launcher
gharness.ps1         Windows PowerShell launcher
```

---

## Where We Need the Most Help

GemmaHarness is an honest Beta. Contributions are especially welcome on:

1. **Windows field testing** — interactive REPL ergonomics, arrow-key history, and paste behavior in CMD, PowerShell, and Windows Terminal.
2. **Test isolation & speed** — migrating older SQLite tests to temporary directories so CI runs identically on fresh clones.
3. **Dual-manifest cleanup** — unifying `core_manifest.json` and `engine_manifest.json` preflight diagnostics cleanly.
4. **Cycle v2 write steps** — expanding safe, approval-gated automated edit/verify workflows beyond read-only default audit steps.
5. **Packaging & CLI polish** — `pipx`/wheel install ergonomics and clearer first-run onboarding.

See **[CONTRIBUTING.md](CONTRIBUTING.md)** to get started.

---

## Verification

```bash
python3 tools/verify_beta.py --fast
```

Windows:

```powershell
py -3 -X utf8 tools\verify_beta.py --fast
```

---

## License & Author

Copyright (C) 2026 **Tanay D Naidoo** (Lite Agent Labs)  
Licensed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — see [COPYRIGHT.md](COPYRIGHT.md) and [LICENSE](LICENSE).
