# 解除 Windows 对 ets-bot.exe 的拦截（SmartScreen / Defender）
# 用法（管理员 PowerShell）:
#   powershell -ExecutionPolicy Bypass -File .\unblock.ps1
#
# 说明：exe 是本地打包的、未数字签名，Windows 可能以"未知发布者"或
#       Defender 启发式规则拦截。本脚本把 exe 加入 Defender 排除项。

$ErrorActionPreference = 'SilentlyContinue'
$exe = Join-Path $PSScriptRoot 'dist\ets-bot.exe'
if (-not (Test-Path $exe)) {
    Write-Host "[!!] 找不到 $exe（先运行 build_exe.ps1 打包）" -ForegroundColor Red
    exit 1
}

Write-Host "== 解除 Windows 拦截 ==" -ForegroundColor Cyan

# 1) 去掉"来自 Internet"标记（若存在；本地打包通常没有）
Unblock-File -Path $exe
Write-Host "[OK] 已调用 Unblock-File" -ForegroundColor Green

# 2) 需要管理员权限才能加 Defender 排除项
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "[!!] 需要管理员权限才能添加 Defender 排除项。" -ForegroundColor Yellow
    Write-Host "     请右键 PowerShell / Windows Terminal →「以管理员身份运行」，再执行本脚本。" -ForegroundColor Yellow
    exit 1
}

# 3) 加入 Defender 排除（文件 + 进程）
Add-MpPreference -ExclusionPath $exe
Add-MpPreference -ExclusionProcess 'ets-bot.exe'
Write-Host "[OK] 已加入 Defender 排除：$exe" -ForegroundColor Green

# 4) 若之前被隔离，尝试恢复
$restored = 0
Get-MpThreatDetection | Where-Object { $_.Resources -match 'ets-bot' } | ForEach-Object {
    Restore-MpThreat -ThreatID $_.ThreatID
    $restored++
}
if ($restored -gt 0) { Write-Host "[OK] 已恢复 $restored 个被隔离项" -ForegroundColor Green }

Write-Host ""
Write-Host "完成。现在双击 dist\ets-bot.exe 应该不再被拦截。" -ForegroundColor Cyan
Write-Host ""
Write-Host "如果仍被 SmartScreen 拦（不是 Defender）:" -ForegroundColor Yellow
Write-Host "  点「更多信息」→「仍要运行」即可（仅首次）。" -ForegroundColor White
Write-Host "  要给所有人彻底免拦截，只能购买代码签名证书（约 ¥1000+/年）。" -ForegroundColor White
