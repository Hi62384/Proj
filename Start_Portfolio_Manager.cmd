@echo off
setlocal
cd /d "%~dp0"
set "PM_APP=%~dp0apps\codex_desktop_assistant"
if not exist "%PM_APP%\.venv\Scripts\pythonw.exe" (
  echo Portfolio Manager needs the bundled Python environment.
  echo Run Setup_Portfolio_Manager.cmd, then try again.
  pause
  exit /b 1
)
start "" /b "%PM_APP%\.venv\Scripts\pythonw.exe" "%PM_APP%\run.py" --standalone %*
