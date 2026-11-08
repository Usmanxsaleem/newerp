@echo off
setlocal
cd /d "%~dp0"
title Build NewERP Windows Application
set "LOG=%CD%\build-newerp-log.txt"
>"%LOG%" echo NewERP Windows build log - %DATE% %TIME%
echo ==================================================
echo NewERP - Windows Standalone Build
echo Build computer only: Python 3.12 x64 required
echo The CLIENT computer will NOT need Python.
echo ==================================================
where py >nul 2>&1
if errorlevel 1 goto no_python
py -3.12 -c "import sys,struct; raise SystemExit(0 if sys.version_info[:2]==(3,12) and struct.calcsize('P')*8==64 else 1)" >>"%LOG%" 2>&1
if errorlevel 1 goto wrong_python
if not exist ".buildenv\Scripts\python.exe" py -3.12 -m venv .buildenv >>"%LOG%" 2>&1
if errorlevel 1 goto failed
.buildenv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements-build.txt >>"%LOG%" 2>&1
if errorlevel 1 goto failed
.buildenv\Scripts\python.exe -m PyInstaller --noconfirm --clean NewERP.spec >>"%LOG%" 2>&1
if errorlevel 1 goto failed
if not exist "dist\NewERP\NewERP.exe" goto failed
if exist "NewERP_Client" rmdir /s /q "NewERP_Client"
mkdir "NewERP_Client"
xcopy "dist\NewERP\*" "NewERP_Client\" /E /I /Y >>"%LOG%" 2>&1
if errorlevel 1 goto failed
copy "START_NEWERP.bat" "NewERP_Client\START_NEWERP.bat" >nul
copy "CLIENT_README.txt" "NewERP_Client\CLIENT_README.txt" >nul
if exist "NewERP.zip" del "NewERP.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'NewERP_Client\*' -DestinationPath 'NewERP.zip' -Force" >>"%LOG%" 2>&1
if errorlevel 1 goto failed
echo.
echo BUILD SUCCESS. Client package: %CD%\NewERP.zip
echo Client does not need Python installed.
echo See build-newerp-log.txt for build output.
pause
exit /b 0
:no_python
echo Python Launcher not found on BUILD computer. Install Python 3.12 x64.>>"%LOG%"
goto failed
:wrong_python
echo Python 3.12 x64 is required on BUILD computer.>>"%LOG%"
goto failed
:failed
echo BUILD FAILED. See build-newerp-log.txt.>>"%LOG%"
type "%LOG%"
pause
exit /b 1
