@echo off
setlocal
cd /d "%~dp0"
if not exist "NewERP.exe" (
  echo NewERP.exe was not found. Please extract the complete client ZIP first.
  pause
  exit /b 1
)
start "Plastic Bottle ERP" "%~dp0NewERP.exe"
