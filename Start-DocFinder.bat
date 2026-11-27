@echo off
chcp 936 >nul 2>nul
cd /d "%~dp0"

rem 优先使用 pythonw.exe，无黑框启动托盘搜索窗口
set "PYW="
for %%P in (pythonw.exe) do if not defined PYW set "PYW=%%~$PATH:P"
if not defined PYW if exist "%~dp0.venv\Scripts\pythonw.exe" set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not defined PYW if exist "%~dp0venv\Scripts\pythonw.exe" set "PYW=%~dp0venv\Scripts\pythonw.exe"

if defined PYW goto run_pythonw

where python >nul 2>nul
if errorlevel 1 (
    echo [DocFinder] 未找到 Python，请先安装 Python 3 并加入 PATH。
    pause
    exit /b 1
)
python "%~dp0main.py"
goto check_result

:run_pythonw
start "" /wait "%PYW%" "%~dp0main.py"

:check_result
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
    echo [DocFinder] Python failed with exit code %RC%.
    pause
)
exit /b %RC%
