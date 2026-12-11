# ets-bot 一键安装/检查（管理员 PowerShell）
# 用法:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1

$ErrorActionPreference = 'SilentlyContinue'
$repo = $PSScriptRoot
$parent = Split-Path -Parent $repo

Write-Host "== ets-bot 安装/检查 ==" -ForegroundColor Cyan

# 1) E听说 客户端
$ets = 'C:\Program Files (x86)\ETS'
if (Test-Path (Join-Path $ets 'ETSShell.exe')) {
    Write-Host "[OK] E听说 客户端: $ets" -ForegroundColor Green
} else {
    Write-Host "[!!] 未找到 E听说 客户端: $ets（如用其它 CEF 应用，请改 config.json 的 ets_dir）" -ForegroundColor Yellow
}

# 2) VB-Cable 虚拟声卡
$dev = Get-PnpDevice | Where-Object { $_.FriendlyName -match 'VB-Audio' -and $_.Class -eq 'MEDIA' }
if ($dev) {
    Write-Host "[OK] VB-Cable 已安装（Status=$($dev.Status)）" -ForegroundColor Green
} else {
    Write-Host "[..] 未检测到 VB-Cable" -ForegroundColor Yellow
    $inf = Join-Path $parent 'vbcable\vbMmeCable64_win10.inf'
    $installer = Join-Path $parent 'install_vbcable.py'
    if ((Test-Path $inf) -and (Test-Path $installer)) {
        Write-Host "     使用本地驱动安装..." -ForegroundColor Gray
        python $installer $inf
        Write-Host "[OK] VB-Cable 安装完成（可能需要重启）" -ForegroundColor Green
    } else {
        Write-Host "     请手动安装 VB-Cable： https://vb-audio.com/Cable/" -ForegroundColor Yellow
    }
}

# 3) Python 依赖
python -c "import aiohttp, edge_tts, sounddevice" 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "[OK] Python 依赖 (aiohttp, edge-tts, sounddevice)" -ForegroundColor Green
} else {
    Write-Host "[..] 安装 Python 依赖..." -ForegroundColor Yellow
    python -m pip install -e $repo
}

# 4) 配置
if (-not (Test-Path (Join-Path $repo 'config.json'))) {
    Copy-Item (Join-Path $repo 'config.example.json') (Join-Path $repo 'config.json')
    Write-Host "[OK] 已生成 config.json（请按需修改）" -ForegroundColor Green
}

Write-Host ""
Write-Host "安装/检查完成。下一步：" -ForegroundColor Cyan
Write-Host "  python -m ets_bot.run setup     # 检查并启动客户端" -ForegroundColor White
Write-Host "  python -m ets_bot.run list      # 列出作业" -ForegroundColor White
Write-Host "  python -m ets_bot.run do 1      # 做第一份作业" -ForegroundColor White
