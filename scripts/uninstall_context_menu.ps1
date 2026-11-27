# DocFinder 右键菜单卸载脚本（Windows PowerShell 5.1，免管理员权限）
# 删除 HKCU 下的 DocFinderTag 菜单项（文件与文件夹两类）

$ErrorActionPreference = 'Stop'

function Remove-DocFinderMenu {
    param([string]$BasePath)

    $keyPath = $BasePath + '\DocFinderTag'
    try {
        [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKeyTree($keyPath, $false)
        Write-Host "已删除：HKCU:\$keyPath" -ForegroundColor Green
    }
    catch {
        Write-Host "删除失败 HKCU:\$keyPath -> $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

Remove-DocFinderMenu 'Software\Classes\*\shell'
Remove-DocFinderMenu 'Software\Classes\Directory\shell'

Write-Host 'DocFinder 右键菜单已卸载。' -ForegroundColor Green
Write-Host '重新安装请运行 scripts\install_context_menu.ps1' -ForegroundColor Gray
