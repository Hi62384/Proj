@echo off
setlocal
cd /d "%~dp0apps\codex_desktop_assistant"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.lock.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto failed
pushd ..\..
"apps\codex_desktop_assistant\.venv\Scripts\python.exe" -m portfolio_manager.install_node_runtime
if errorlevel 1 echo Portfolio Manager can start, but isolated JavaScript tests need a Linux Node runtime.
popd
echo Portfolio Manager is ready. Open Start_Portfolio_Manager.cmd.
exit /b 0
:failed
echo Portfolio Manager setup failed. Review the error above.
pause
exit /b 1
