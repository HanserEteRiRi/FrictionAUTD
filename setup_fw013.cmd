@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv013\Scripts\python.exe" (
    if exist "..\UltraSleep_FW013\.venv013\Scripts\python.exe" (
        "..\UltraSleep_FW013\.venv013\Scripts\python.exe" -m venv .venv013
    ) else (
        py -3.11 -m venv .venv013
    )
    if errorlevel 1 goto failed
)
".venv013\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv013\Scripts\python.exe" autd_manager.py --offline
if errorlevel 1 goto failed
echo Setup completed. Next run check_fw013.cmd.
exit /b 0
:failed
echo Setup failed. Copy the complete error output.
exit /b 1
