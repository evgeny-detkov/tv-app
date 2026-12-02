@echo off
cd /d "%~dp0"
rem Change these values to configure the test.
set "COUNT=10"
set "BASE=http://localhost:8073"
set "TIMEOUT=20"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Count %COUNT% -Base "%BASE%" -Timeout %TIMEOUT%
echo.
echo Load test stopped. Exit code: %ERRORLEVEL%
pause
