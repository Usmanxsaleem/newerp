@echo off
setlocal
cd /d "%~dp0"
REM Use the supported Python-based review launcher; this package is not a compiled EXE.
call start_windows.bat
endlocal
