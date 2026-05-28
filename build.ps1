
# ===== RPA 自动化工具 - 打包构建脚本 =====
# 用法：.\build.ps1
#
# PyInstaller 打包命令：
#   pyinstaller --onedir --windowed --icon=app_icon.ico --name=RPA
#               --hidden-import=keyboard --exclude=PyQt5
#               --add-data "app_icon.ico;." --distpath=dist
#               --workpath=build --noconfirm Automation.py
#
# 参数说明：
#   --onedir             输出为文件夹（启动快，易调试）
#   --windowed           不显示控制台窗口
#   --icon=app_icon.ico  设置 exe 图标
#   --name=RPA           输出 exe 名称
#   --hidden-import=keyboard   keyboard 库需显式导入
#   --exclude=PyQt5       排除环境中多余的同类型框架
#   --add-data            打包额外文件进 _internal/
#   --distpath / --workpath  输出/临时目录
# ===========================================

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  RPA Automation Tool - Build Script" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectDir

Write-Host "[1/3] Cleaning old builds..." -ForegroundColor Yellow
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
Write-Host "  Done" -ForegroundColor Green

Write-Host "[2/3] Running PyInstaller..." -ForegroundColor Yellow
$pyargs = @(
    "--onedir"
    "--windowed"
    "--icon=app_icon.ico"
    "--name=RPA"
    "--hidden-import=keyboard"
    "--exclude=PyQt5"
    '--add-data=app_icon.ico;.'
    "--distpath=dist"
    "--workpath=build"
    "--noconfirm"
    "Automation.py"
)

pyinstaller $pyargs

if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Build failed!" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}
Write-Host "  Done" -ForegroundColor Green

Write-Host "[3/3] Creating user data directory..." -ForegroundColor Yellow
$outDir = "dist\RPA\projects"
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
Write-Host "  Done" -ForegroundColor Green

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  BUILD SUCCESSFUL!" -ForegroundColor Green
Write-Host "  Output: dist\RPA\RPA.exe" -ForegroundColor White
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "NOTES:" -ForegroundColor Yellow
Write-Host "  - User projects are saved in projects\ directory"
Write-Host "  - F8 hotkey uses Win32 API (no admin required)"
Write-Host "  - If antivirus flags it, add an exclusion"
Write-Host ""
Read-Host "Press Enter to exit"
