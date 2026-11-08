@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Plastic Bottle ERP v3.2.2 - Launcher
if not exist ".venv\Scripts\python.exe" (
  echo ERP environment not found. Running installer first...
  call install_windows.bat
  if errorlevel 1 (
    echo Installation failed. Please check install-log.txt.
    pause
    exit /b 1
  )
)
.venv\Scripts\python.exe -c "import sys; raise SystemExit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 else 1)" >nul 2>&1
if errorlevel 1 (
  echo ERROR: The ERP environment is not Python 3.12 x64.
  echo Run install_windows.bat to rebuild the environment.
  pause
  exit /b 1
)
for /f %%P in ('".venv\Scripts\python.exe" select_free_port.py') do set "ERP_PORT=%%P"
if not defined ERP_PORT (
  echo ERROR: Could not find an available local port between 8000 and 8030.
  pause
  exit /b 1
)
echo.
echo Plastic Bottle ERP v3.2.2
echo A local ERP server will start on port %ERP_PORT%.
if not "%ERP_PORT%"=="8000" echo Port 8000 is already in use by another app. This copy will use port %ERP_PORT% instead.
echo The browser will open after the server responds.
echo Keep the separate server window open while using the ERP.
echo.
start "Plastic Bottle ERP Server - Port %ERP_PORT%" /D "%~dp0" "%~dp0.venv\Scripts\python.exe" "%~dp0run.py"
set "READY=0"
for /L %%I in (1,1,30) do (
  if "!READY!"=="0" (
    ".venv\Scripts\python.exe" -c "import socket,sys; s=socket.socket(); s.settimeout(.25); sys.exit(0 if s.connect_ex(('127.0.0.1',int(sys.argv[1])))==0 else 1)" %ERP_PORT% >nul 2>&1
    if not errorlevel 1 set "READY=1"
  )
  if "!READY!"=="0" timeout /t 1 /nobreak >nul
)
if not "%READY%"=="1" goto :notready
start "" "http://127.0.0.1:%ERP_PORT%/"
echo ERP is running at http://127.0.0.1:%ERP_PORT%/
echo You can close this launcher window. Do NOT close the separate ERP server window.
pause
exit /b 0

:notready
echo.
echo ERROR: ERP did not respond on port %ERP_PORT% within 30 seconds.
echo Check the separate server window for the traceback/error.
echo The previous ERP instance on port 8000, if any, was not stopped or modified.
pause
exit /b 1
