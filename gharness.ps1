# GemmaHarness Beta launcher for Windows PowerShell
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:GHARNESS_HOME = $PSScriptRoot
$launcher = Join-Path $PSScriptRoot "bin\gharness_win.py"
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -X utf8 $launcher @args
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python -X utf8 $launcher @args
} else {
    Write-Error "Python 3.10+ not found on PATH. Install from python.org."
    exit 1
}
