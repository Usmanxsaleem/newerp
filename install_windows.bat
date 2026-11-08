@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Plastic Bottle ERP - Guided Installer
set "LOG=%~dp0install-log.txt"
> "%LOG%" echo Plastic Bottle ERP installer log
>> "%LOG%" echo Started: %DATE% %TIME%
>> "%LOG%" echo Folder: %CD%
echo ==================================================
echo Plastic Bottle ERP - Guided Installer
echo Python 3.12 x64 is required. Internet is needed for first setup.
echo Log: "%LOG%"
echo ==================================================
echo.
call :install >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
echo.
echo ---------------- INSTALL LOG ----------------
type "%LOG%"
echo ------------------------------------------------
if not "%RC%"=="0" goto failed
echo.
echo SUCCESS: ERP setup completed.
echo Now double-click start_windows.bat.
echo.
pause
exit /b 0
:failed
echo.
echo INSTALLATION FAILED (code %RC%).
echo Please send install-log.txt to support.
echo.
pause
exit /b %RC%
:install
where py >nul 2>&1
if errorlevel 1 (
  echo ERROR: Python Launcher 'py' not found.
  echo Install Python 3.12 x64 from https://www.python.org/downloads/release/python-31210/
  echo Enable Python Launcher and Add Python to PATH.
  exit /b 10
)
py -3.12 -c "import sys,struct; print('Python:',sys.version); print('Architecture:',struct.calcsize('P')*8); raise SystemExit(0 if sys.version_info[:2]==(3,12) and struct.calcsize('P')*8==64 else 1)"
if errorlevel 1 (
  echo Python 3.12 was not registered. Trying Python install manager: py install 3.12
  py install 3.12
  if errorlevel 1 (
    echo ERROR: Could not install/find Python 3.12.
    echo Run 'py -0p' in Command Prompt and install Python 3.12 x64.
    exit /b 11
  )
  py -3.12 -c "import sys,struct; print('Python:',sys.version); print('Architecture:',struct.calcsize('P')*8); raise SystemExit(0 if sys.version_info[:2]==(3,12) and struct.calcsize('P')*8==64 else 1)"
  if errorlevel 1 exit /b 11
)
if exist ".venv\Scripts\python.exe" (
  .venv\Scripts\python.exe -c "import sys; raise SystemExit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 else 1)" >nul 2>&1
  if errorlevel 1 (
    echo Removing incompatible virtual environment...
    rmdir /s /q .venv
    if exist ".venv\Scripts\python.exe" exit /b 12
  )
)
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo ERROR: Failed to create virtual environment.
    exit /b 13
  )
)
if not exist ".venv\Scripts\python.exe" (
  echo ERROR: Virtual environment Python was not created.
  exit /b 13
)
echo Updating pip...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --upgrade pip
if errorlevel 1 (
  echo WARNING: pip upgrade failed. Continuing with existing pip...
)
echo Installing ERP dependencies...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-warn-script-location -r requirements.txt
if errorlevel 1 (
  echo ERROR: Dependency installation failed. Check internet/proxy/firewall and this log.
  exit /b 15
)
echo Verifying installed dependencies...
.venv\Scripts\python.exe -c "import fastapi,uvicorn,pydantic,openpyxl,pdfplumber,reportlab,xlrd; print('Dependency verification passed.')"
if errorlevel 1 exit /b 16
exit /b 0
