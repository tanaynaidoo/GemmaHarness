@echo off
setlocal
set PYTHONUTF8=1
set GHARNESS_HOME=%~dp0
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 -X utf8 "%~dp0bin\gharness_win.py" %*
) else (
  python -X utf8 "%~dp0bin\gharness_win.py" %*
)
