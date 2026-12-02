@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Run Setup_Computer_Bridge.cmd, then try again.
  pause
  exit /b 1
)
start "" /b ".venv\Scripts\pythonw.exe" "run.py" --bridge %*
