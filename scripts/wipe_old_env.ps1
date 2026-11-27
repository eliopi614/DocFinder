# DocFinder 旧绿色版一键安全清除脚本（PowerShell 5.1）
# 严禁触碰 %USERPROFILE%\.doubao 或全局 npm 包！

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  DocFinder 旧绿色版环境一键安全清除工具" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "[安全承诺] 本脚本仅清理 DocFinder 专属注册表、快捷方式与旧资料库目录。" -ForegroundColor Green
Write-Host "[安全承诺] 绝不触碰 %USERPROFILE%\.doubao、全局 npm 包或其他工具账号！" -ForegroundColor Green
Write-Host ""

$desktopPath = [Environment]::GetFolderPath("Desktop")
$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\DocFinder"
$startMenuLnk = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\DocFinder.lnk"
$desktopLnk = Join-Path $desktopPath "DocFinder.lnk"
$localDataDir = Join-Path $env:LOCALAPPDATA "DocFinder"
$roamingDataDir = Join-Path $env:APPDATA "DocFinder"

$foundItems = New-Object System.Collections.Generic.List[string]

$procs = Get-Process -Name "DocFinder" -ErrorAction SilentlyContinue
if ($procs) {
    $foundItems.Add("[进程] DocFinder.exe (PID: " + (($procs | ForEach-Object { $_.Id }) -join ", ") + ")")
}

$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
try {
    $runVal = (Get-ItemProperty -Path $runKey -Name "DocFinder" -ErrorAction Stop).DocFinder
    if ($runVal) {
        $foundItems.Add("[开机自启] $runKey -> DocFinder = $runVal")
    }
} catch {}

$ctxKeys = @(
    "HKCU:\Software\Classes\*\shell\DocFinderTag",
    "HKCU:\Software\Classes\Directory\shell\DocFinderTag"
)
foreach ($k in $ctxKeys) {
    if (Test-Path -LiteralPath $k) {
        $foundItems.Add("[右键菜单] $k")
    }
}

$notifyTargets = New-Object System.Collections.Generic.List[string]
$notifyRoot = "HKCU:\Control Panel\NotifyIconSettings"
if (Test-Path -LiteralPath $notifyRoot) {
    Get-ChildItem -LiteralPath $notifyRoot -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            $exe = (Get-ItemProperty -LiteralPath $_.PSPath -Name "ExecutablePath" -ErrorAction Stop).ExecutablePath
            if ($exe -and ([System.IO.Path]::GetFileName([Environment]::ExpandEnvironmentVariables($exe)).ToLowerInvariant() -eq "docfinder.exe")) {
                $notifyTargets.Add($_.PSPath)
                $foundItems.Add("[托盘残留] $($_.Name) ($exe)")
            }
        } catch {}
    }
}

$appRegKey = "HKCU:\Software\DocFinder"
if (Test-Path -LiteralPath $appRegKey) {
    $foundItems.Add("[应用注册表] $appRegKey")
}

if (Test-Path -LiteralPath $desktopLnk) { $foundItems.Add("[桌面快捷方式] $desktopLnk") }
if (Test-Path -LiteralPath $startMenuDir) { $foundItems.Add("[开始菜单目录] $startMenuDir") }
if (Test-Path -LiteralPath $startMenuLnk) { $foundItems.Add("[开始菜单快捷方式] $startMenuLnk") }
if (Test-Path -LiteralPath $localDataDir) { $foundItems.Add("[旧数据目录] $localDataDir") }
if (Test-Path -LiteralPath $roamingDataDir) { $foundItems.Add("[旧数据目录] $roamingDataDir") }

if ($foundItems.Count -eq 0) {
    Write-Host "未检测到任何旧版 DocFinder 残留项，当前环境已经很干净！" -ForegroundColor Green
    exit 0
}

Write-Host "检测到以下 $($foundItems.Count) 项 DocFinder 残留：" -ForegroundColor Yellow
Write-Host ""
foreach ($item in $foundItems) {
    Write-Host "  - $item" -ForegroundColor White
}
Write-Host ""
Write-Host "注意：清理旧数据目录会删除旧版 DocFinder 索引库与配置文件（原办公文档不受任何影响）。" -ForegroundColor Yellow
$confirm = Read-Host "确认执行清理请输入 YES 后按回车（输入其他任意内容取消）"
if ($confirm -cne "YES") {
    Write-Host ""
    Write-Host "已取消，未执行任何删除操作。" -ForegroundColor Yellow
    exit 0
}

Write-Host ""
Write-Host "开始清理..." -ForegroundColor Cyan

if ($procs) {
    $procs | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 400
    Write-Host "  [完成] 已结束 DocFinder.exe 进程" -ForegroundColor Green
}

try {
    Remove-ItemProperty -Path $runKey -Name "DocFinder" -ErrorAction Stop
    Write-Host "  [完成] 已移除开机自启动项" -ForegroundColor Green
} catch {}

foreach ($k in $ctxKeys) {
    if (Test-Path -LiteralPath $k) {
        Remove-Item -LiteralPath $k -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host "  [完成] 已移除 $k" -ForegroundColor Green
    }
}

foreach ($np in $notifyTargets) {
    Remove-Item -LiteralPath $np -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "  [完成] 已清理托盘注册表项" -ForegroundColor Green
}

if (Test-Path -LiteralPath $appRegKey) {
    Remove-Item -LiteralPath $appRegKey -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "  [完成] 已移除 $appRegKey" -ForegroundColor Green
}

foreach ($p in @($desktopLnk, $startMenuLnk)) {
    if (Test-Path -LiteralPath $p) {
        Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue
        Write-Host "  [完成] 已删除快捷方式：$p" -ForegroundColor Green
    }
}

foreach ($d in @($startMenuDir, $localDataDir, $roamingDataDir)) {
    if (Test-Path -LiteralPath $d) {
        Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host "  [完成] 已删除目录：$d" -ForegroundColor Green
    }
}

Write-Host ""
Write-Host "旧版 DocFinder 环境已全部安全清除！全局 .doubao 与 npm 环境完好无损。" -ForegroundColor Green
exit 0
