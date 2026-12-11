# 一键打包 exe（Windows）
# 用法:
#   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1           # 单文件（默认）
#   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1 -Onedir   # 文件夹版（更不易被 Defender 拦截）
#
# 产物: dist\ets-bot.exe（单文件）或 dist\ets-bot\（文件夹）

param([switch]$Onedir)

$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
Set-Location $repo

Write-Host "== 打包 ets-bot.exe（$(if ($Onedir) {'文件夹版'} else {'单文件版'})）==" -ForegroundColor Cyan

# 1) 检查 PyInstaller
python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[..] 安装 PyInstaller..." -ForegroundColor Yellow
    python -m pip install pyinstaller
}
python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[!!] PyInstaller 安装失败" -ForegroundColor Red
    exit 1
}

# 2) 安装项目依赖
Write-Host "[..] 安装项目依赖..." -ForegroundColor Yellow
python -m pip install -e .

# 3) 清理旧产物
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

# 4) 打包
if ($Onedir) {
    Write-Host "[..] PyInstaller 打包中（文件夹版，约 1-2 分钟）..." -ForegroundColor Yellow
    pyinstaller --noconfirm --windowed --onedir --name ets-bot launcher.py
    if (Test-Path (Join-Path $repo 'dist\ets-bot\ets-bot.exe')) {
        $size = [math]::Round((Get-ChildItem (Join-Path $repo 'dist\ets-bot') -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
        Write-Host "[OK] 打包完成: dist\ets-bot\ets-bot.exe（文件夹共 $size MB）" -ForegroundColor Green
    } else {
        Write-Host "[!!] 打包失败，请查看上方日志" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[..] PyInstaller 打包中（单文件版，约 1-3 分钟）..." -ForegroundColor Yellow
    pyinstaller --noconfirm ets-bot.spec
    if (Test-Path (Join-Path $repo 'dist\ets-bot.exe')) {
        $size = [math]::Round((Get-Item (Join-Path $repo 'dist\ets-bot.exe')).Length / 1MB, 1)
        Write-Host "[OK] 打包完成: dist\ets-bot.exe ($size MB)" -ForegroundColor Green
    } else {
        Write-Host "[!!] 打包失败，请查看上方日志" -ForegroundColor Red
        exit 1
    }
}

Write-Host ""
Write-Host "提示：如果双击被 Windows 拦截，运行 unblock.ps1（管理员）把 exe 加入 Defender 排除项。" -ForegroundColor Yellow
