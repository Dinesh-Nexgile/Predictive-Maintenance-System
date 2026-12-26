@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
set "BASE=.offline\python\cpython-3.14.11-windows-x86_64-none\python.exe"
set "APP=.venv\Scripts\python.exe"
if not exist "%BASE%" goto missing
if not exist "demo-kit.json" goto missing
if exist ".venv\Scripts\aimi.exe" goto check
echo Installing the local Python packages. This may take a few minutes.
"%BASE%" -s scripts\bootstrap.py --prebuilt
if errorlevel 1 goto failed
goto launch
:check
"%BASE%" -s scripts\package_demo.py --verify
if errorlevel 1 goto failed
:launch
"%APP%" -s -m aimi.cli.main demo start --home runtime --port 18765
if errorlevel 1 goto failed
echo.
echo Open http://127.0.0.1:18765/ in your browser.
echo Find local demo accounts in runtime\demo-accounts.txt.
echo Use Stop Demo.cmd before moving or replacing this directory.
pause
exit /b 0
:missing
echo Extract the complete Windows demo ZIP to a local folder first.
:failed
echo Startup failed. See docs\operator.md for troubleshooting.
pause
exit /b 1
