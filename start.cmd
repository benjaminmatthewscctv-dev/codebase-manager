@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"

if /i "%~1"=="status" (
  python "%ROOT%\cbm.py" keep status
  exit /b %errorlevel%
)
if /i "%~1"=="restart" (
  python "%ROOT%\cbm.py" keep restart %2
  exit /b %errorlevel%
)
if /i "%~1"=="serve" (
  python "%ROOT%\cbm.py" serve
  exit /b %errorlevel%
)
if /i "%~1"=="bootstrap" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\scripts\bootstrap.ps1" %2 %3 %4
  exit /b %errorlevel%
)

python "%ROOT%\cbm.py" keep status >nul 2>&1
if %errorlevel%==0 (
  python "%ROOT%\cbm.py" keep status
  echo.
  echo Dashboard: http://127.0.0.1:8765
  echo Usage: start.cmd [status ^| restart ^| serve ^| bootstrap]
  exit /b 0
)

echo Starting Dispatch in the foreground (run "start.cmd bootstrap" once to register the background startup task)...
python "%ROOT%\cbm.py" serve
