# LogicLab 内核构建封装（Windows PowerShell 5.1 / PowerShell 7 通用）
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_core.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_core.ps1 -Check
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_core.ps1 -Clean
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_core.ps1 -Jobs 8
#
# 实际构建逻辑在 tools/build_core.py（跨平台），本脚本只做参数转发。
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Clean,
    [int]$Jobs = 0
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }

$Root = Split-Path -Parent $PSScriptRoot
$PyScript = Join-Path $PSScriptRoot "build_core.py"

if (-not (Test-Path $PyScript)) {
    Write-Host "[错误] 找不到 tools\build_core.py" -ForegroundColor Red
    exit 1
}

$Python = @()
if (Get-Command python -ErrorAction SilentlyContinue) {
    $Python = @("python")
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $Python = @("py", "-3")
} else {
    Write-Host "[错误] 未找到 Python，请安装 Python 3.10+ 并加入 PATH" -ForegroundColor Red
    exit 1
}

$Call = $Python + @($PyScript)
if ($Check) { $Call += "--check" }
if ($Clean) { $Call += "--clean" }
if ($Jobs -gt 0) { $Call += @("--jobs", "$Jobs") }

Set-Location $Root
Write-Host "=== LogicLab 内核构建（$($Python[0])） ===" -ForegroundColor Cyan
& $Call[0] $Call[1..($Call.Count - 1)]
$Code = $LASTEXITCODE

if ($Code -ne 0) {
    Write-Host ""
    Write-Host "[失败] 内核构建返回码 $Code" -ForegroundColor Red
    Write-Host "       请确认 CMake 或 MinGW（C:\mingw64\bin）可用。" -ForegroundColor Yellow
    exit $Code
}
Write-Host ""
Write-Host "[完成] 内核构建成功" -ForegroundColor Green
exit 0
