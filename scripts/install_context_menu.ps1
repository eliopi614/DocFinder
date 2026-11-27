# DocFinder 右键菜单安装脚本（Windows PowerShell 5.1，免管理员权限）
# 注册位置：
#   HKCU:\Software\Classes\*\shell\DocFinderTag          → 文件
#   HKCU:\Software\Classes\Directory\shell\DocFinderTag  → 文件夹
# 冻结包直接运行 DocFinder.exe，源码目录沿用 Tag-Files.bat。

param([switch]$PrintCommand)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
} catch {}

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$InstallRoot = Split-Path -Parent $ProjectRoot

$DocFinder = $null
foreach ($candidate in @(
    (Join-Path $ProjectRoot 'DocFinder.exe'),
    (Join-Path $InstallRoot 'DocFinder.exe')
)) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $DocFinder = $candidate
        break
    }
}

$TagBat = $null
foreach ($candidate in @(
    (Join-Path $ProjectRoot 'Tag-Files.bat'),
    (Join-Path $InstallRoot 'Tag-Files.bat')
)) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $TagBat = $candidate
        break
    }
}

$MenuText = 'DocFinder 打标签'
if ($DocFinder) {
    $CommandValue = '"' + $DocFinder + '" --tag "%1"'
    $IconValue = $DocFinder + ',0'
} elseif ($TagBat) {
    $CommandValue = '"' + $TagBat + '" "%1"'
    $IconValue = (Join-Path $env:SystemRoot 'System32\shell32.dll') + ',43'
} else {
    Write-Host "找不到 DocFinder.exe 或 Tag-Files.bat：$ProjectRoot（及上级目录 $InstallRoot）" -ForegroundColor Red
    exit 1
}

if ($PrintCommand) {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    [Console]::WriteLine($CommandValue)
    exit 0
}

function Register-DocFinderMenu {
    param([string]$BasePath)

    $verbPath = $BasePath + '\DocFinderTag'
    $cmdPath  = $BasePath + '\DocFinderTag\command'

    $verb = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($verbPath)
    $verb.SetValue('', $MenuText, [Microsoft.Win32.RegistryValueKind]::String)
    # Document = 每个选中项各启动一次进程（多选聚合由程序内部 TCP 端口完成）
    $verb.SetValue('MultiSelectModel', 'Document', [Microsoft.Win32.RegistryValueKind]::String)
    $verb.SetValue('Icon', $IconValue, [Microsoft.Win32.RegistryValueKind]::String)
    $verb.Close()

    $cmd = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($cmdPath)
    $cmd.SetValue('', $CommandValue, [Microsoft.Win32.RegistryValueKind]::String)
    $cmd.Close()
}

Register-DocFinderMenu 'Software\Classes\*\shell'
Register-DocFinderMenu 'Software\Classes\Directory\shell'

Write-Host 'DocFinder 右键菜单已安装（文件 + 文件夹，仅当前用户）。' -ForegroundColor Green
Write-Host "命令：$CommandValue" -ForegroundColor Gray
Write-Host '提示：Windows 11 需在右键菜单中点击「显示更多选项」才能看到该菜单项。' -ForegroundColor Yellow
Write-Host '如需卸载，请运行 scripts\uninstall_context_menu.ps1' -ForegroundColor Gray
