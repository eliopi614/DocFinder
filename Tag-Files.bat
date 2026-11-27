@echo off
chcp 936 >nul 2>nul
cd /d "%~dp0"

rem 资源管理器右键菜单入口：多选时会为每个文件各调用一次本脚本，
rem 由 main.py 内部的本地 TCP 端口 48921 做 350ms 聚合，最终只弹一个打标窗口。
if "%~1"=="" exit /b 0

set "PYW="
for %%P in (pythonw.exe) do if not defined PYW set "PYW=%%~$PATH:P"
if not defined PYW if exist "%~dp0.venv\Scripts\pythonw.exe" set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not defined PYW if exist "%~dp0venv\Scripts\pythonw.exe" set "PYW=%~dp0venv\Scripts\pythonw.exe"

if defined PYW (
    start "" /b "%PYW%" "%~dp0main.py" --tag %*
    exit /b 0
)

where python >nul 2>nul
if errorlevel 1 (
    echo [DocFinder] 未找到 Python，请先安装 Python 3 并加入 PATH。
    pause
    exit /b 1
)
python "%~dp0main.py" --tag %*
exit /b 0
