# Windows Setup & Usage Guide

GemmaHarness Beta runs natively on **Windows 10 and Windows 11** using Python 3.10+ (pure standard library — zero `pip install` required, zero external APIs).

## 1. Prerequisites

1. Install **Python 3.10 or newer** (3.12 / 3.13 / 3.14 supported) from [python.org/downloads/windows](https://www.python.org/downloads/windows/).
2. During installation, check **"Add python.exe to PATH"** and keep the **py launcher** enabled.
3. Optional (recommended): use **Windows Terminal** (built into Windows 11, free on Microsoft Store for Windows 10) for crisp box-drawing characters and ANSI colors.

Verify Python in Command Prompt or PowerShell:

```powershell
py -3 --version
```

## 2. Clone or Download

```powershell
git clone https://github.com/tanaynaidoo/GemmaHarness.git
cd GemmaHarness
```

## 3. Launch GemmaHarness on Windows

Use either included launcher from the repository root:

### Option A — Command Prompt (`cmd.exe`)

```bat
gharness.cmd
```

Pass CLI arguments directly if needed:

```bat
gharness.cmd --help
```

### Option B — PowerShell

```powershell
.\gharness.ps1
```

If PowerShell blocks local scripts, run once for your user account:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Or run the launcher directly with Python:

```powershell
py -3 -X utf8 bin\gharness_win.py
```

## 4. What `bin\gharness_win.py` Handles Automatically

Without modifying the frozen core in `bin\gharness.py`, the Windows launcher configures:

- **UTF-8 I/O** (`PYTHONUTF8=1` and `reconfigure(encoding="utf-8", errors="replace")`) so box-drawing panels render cleanly.
- **Windows VT ANSI mode** (`ENABLE_VIRTUAL_TERMINAL_PROCESSING`) for color output in Windows Terminal and modern `cmd.exe`.
- **Pure-Python compatibility shims** for POSIX-only stdlib modules (`termios`, `tty`, `readline`) so imports succeed cleanly on Windows.
- **Non-blocking console polling shim** wrapping `select.select` with `msvcrt.kbhit()` for stdin (avoiding `WinError 10038` on non-socket file descriptors).

## 5. Quick Smoke Check on Windows

```powershell
py -3 -X utf8 tools\verify_beta.py --fast
```

Inside the interactive REPL, try:

```text
/cycle v2 guide
/cycle v2 diag
/cycle v2 run audit --auto
$$ $help
```

## 6. Known Windows Notes & Troubleshooting

- **Garbled box-drawing characters:** Use Windows Terminal or run `chcp 65001` before launching `gharness.cmd`.
- **Line endings:** Git may warn about LF/CRLF when committing on Windows; Python handles both cleanly.
- **`python` opens Microsoft Store:** Use `py -3` (the launchers check `py` first automatically).
- **CI Status:** Every push to `main` is verified on both `ubuntu-latest` and `windows-latest` across Python 3.12 and 3.13 via `.github/workflows/ci.yml`.
- **Found a Windows-specific bug?** Please open an issue on GitHub with your Windows version, terminal app, `py -3 --version`, and exact error output.
