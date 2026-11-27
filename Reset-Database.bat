@echo off
rem DocFinder database maintenance tool. Double-click to run.
rem This file is ASCII-only on purpose: all Chinese text lives in the UTF-8 Python script.
cd /d "%~dp0"

set "PY="
for %%P in (python.exe) do if not defined PY set "PY=%%~$PATH:P"
if not defined PY if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"

if not defined PY (
    echo [DocFinder] Python was not found.
    echo Please install Python 3 and add it to PATH, then run this file again.
    pause
    exit /b 1
)

echo Running database maintenance...
"%PY%" "%~dp0scripts\db_maintenance.py"
set "RC=%ERRORLEVEL%"

echo.
pause
exit /b %RC%
