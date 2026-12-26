@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\aimi.exe" goto missing
".venv\Scripts\python.exe" -s -m aimi.cli.main demo stop --home runtime
if errorlevel 1 goto failed
pause
exit /b 0
:missing
echo No local demo installation was found in this folder.
:failed
echo Check docs\operator.md before moving this folder.
pause
exit /b 1
