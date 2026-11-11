@echo off
setlocal
cd /d "%~dp0"
".venv013\Scripts\python.exe" autd_manager.py %*
pause
