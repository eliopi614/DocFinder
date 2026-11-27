@echo off
setlocal
cd /d "%~dp0"
title DocFinder 旧绿色版环境一键安全清除
echo 正在启动 DocFinder 旧环境检测与安全清除工具...
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0wipe_old_env.ps1"
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if not "%EXIT_CODE%"=="0" (
    echo [提示] 清除脚本返回退出码 %EXIT_CODE%。
)
pause
exit /b %EXIT_CODE%
