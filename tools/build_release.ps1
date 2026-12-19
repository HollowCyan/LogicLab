# LogicLab 发布构建脚本（Windows PowerShell 5.1+ / PowerShell 7）
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_release.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_release.ps1 -SkipTests
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_release.ps1 -SkipPackage
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/build_release.ps1 -Clean
#
# 流程：版本号 -> (清理) -> build_core.py -> 依赖检查 -> pytest -> --selftest
#       -> PyInstaller(onedir) -> 复制文档/打赏图/安装脚本 -> 产物 --selftest -> zip + sha256
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipPackage,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }

$Root = Split-Path -Parent $PSScriptRoot
$BuildDir = Join-Path $Root "build"
$LogFile = Join-Path $BuildDir "release.log"
$TranscriptStarted = $false

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Fail([string]$Text) {
    Write-Host ""
    Write-Host "[失败] $Text" -ForegroundColor Red
    Write-Host "日志: $LogFile" -ForegroundColor Yellow
    if ($script:TranscriptStarted) { try { Stop-Transcript | Out-Null } catch { } }
    exit 1
}

$PythonExe = $null
$PythonPrefix = @()
if (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonExe = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonExe = "py"
    $PythonPrefix = @("-3")
} else {
    Write-Host "[失败] 未找到 Python，请安装 Python 3.10+ 并加入 PATH" -ForegroundColor Red
    exit 1
}

function Invoke-Py([string[]]$Arguments, [string]$Label) {
    & $PythonExe @($PythonPrefix + $Arguments)
    if ($LASTEXITCODE -ne 0) { Fail "$Label 失败（退出码 $LASTEXITCODE）" }
}

Set-Location $Root
$env:PYTHONPATH = Join-Path $Root "src"
$env:QT_QPA_PLATFORM = "offscreen"

# ---------------------------------------------------------------- 0. 版本号
$VersionFile = Join-Path $Root "src\logiclab\version.py"
if (-not (Test-Path $VersionFile)) { Write-Host "[失败] 找不到 src/logiclab/version.py" -ForegroundColor Red; exit 1 }
$VersionText = Get-Content $VersionFile -Raw -Encoding UTF8
$match = [regex]::Match($VersionText, '__version__\s*=\s*"([^"]+)"')
if (-not $match.Success) { Write-Host "[失败] 无法从 version.py 读取版本号" -ForegroundColor Red; exit 1 }
$Version = $match.Groups[1].Value
Write-Host "LogicLab $Version 发布构建（Windows）" -ForegroundColor Green

# ---------------------------------------------------------------- 清理
if ($Clean) {
    Write-Step "清理 build/ 与 dist/"
    Remove-Item -Recurse -Force (Join-Path $Root "build") -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force (Join-Path $Root "dist") -ErrorAction SilentlyContinue
}
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
try {
    Start-Transcript -Path $LogFile -Append | Out-Null
    $script:TranscriptStarted = $true
} catch {
    Write-Host "[提示] 无法开启日志转录，继续执行" -ForegroundColor Yellow
}
Remove-Item -Recurse -Force (Join-Path $Root "src\logiclab\__pycache__") -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 1. 内核
Write-Step "1/6 构建 C++ 内核"
$CoreScript = Join-Path $PSScriptRoot "build_core.py"
if (-not (Test-Path $CoreScript)) { Fail "找不到 tools/build_core.py" }
Invoke-Py @($CoreScript) "内核构建 (tools/build_core.py)"
$CoreName = "logiclab_core.dll"
$CoreCandidates = @(
    (Join-Path $Root "src\logiclab\_bin\$CoreName"),
    (Join-Path $Root "build\$CoreName"),
    (Join-Path $Root "build\Release\$CoreName")
)
$CorePath = $null
foreach ($candidate in $CoreCandidates) {
    if (Test-Path $candidate) { $CorePath = $candidate; break }
}
if (-not $CorePath) { Fail "内核 DLL 未生成（已查找 src/logiclab/_bin、build/、build/Release）" }
Write-Host "内核: $CorePath" -ForegroundColor Green

# ---------------------------------------------------------------- 2. 依赖
Write-Step "2/6 检查 Python 依赖"
Invoke-Py @("-c", "import PySide6, pytest; print('PySide6', PySide6.__version__, '| pytest', pytest.__version__)") "Python 依赖检查"
Invoke-Py @("-c", "import PyInstaller; print('PyInstaller', PyInstaller.__version__)") "PyInstaller 检查"

# ---------------------------------------------------------------- 3. 测试
if (-not $SkipTests) {
    Write-Step "3/6 运行测试与自检"
    Invoke-Py @("-m", "pytest", "-q") "pytest"
    Invoke-Py @("-m", "logiclab", "--selftest") "LogicLab 自检"
} else {
    Write-Host "跳过测试（-SkipTests）" -ForegroundColor Yellow
}

# ---------------------------------------------------------------- 4. 打包
if ($SkipPackage) {
    Write-Host "跳过打包（-SkipPackage）" -ForegroundColor Yellow
    if ($script:TranscriptStarted) { try { Stop-Transcript | Out-Null } catch { } }
    Write-Host ""
    Write-Host "LogicLab $Version 构建完成（未打包）。" -ForegroundColor Green
    exit 0
}

Write-Step "4/6 PyInstaller 打包（onedir）"
Invoke-Py @("-m", "PyInstaller", "--noconfirm", "--clean", "LogicLab.spec") "PyInstaller"
$DistDir = Join-Path $Root "dist\LogicLab"
$ExePath = Join-Path $DistDir "LogicLab.exe"
if (-not (Test-Path $ExePath)) { Fail "未生成 dist\LogicLab\LogicLab.exe" }

# ---------------------------------------------------------------- 5. 附加内容
Write-Step "5/6 复制文档 / 打赏图 / 安装脚本"
foreach ($doc in @("README.md", "LICENSE", "CHANGELOG.md")) {
    $src = Join-Path $Root $doc
    if (Test-Path $src) {
        Copy-Item $src (Join-Path $DistDir $doc) -Force
        Write-Host "  + $doc"
    }
}
$DonateDir = Join-Path $Root "assets\donate"
if (Test-Path $DonateDir) {
    $TargetDonate = Join-Path $DistDir "assets\donate"
    New-Item -ItemType Directory -Force -Path $TargetDonate | Out-Null
    Copy-Item (Join-Path $DonateDir "*") $TargetDonate -Force -Recurse -ErrorAction SilentlyContinue
    Write-Host "  + assets\donate\*"
}
$InstallerDir = Join-Path $Root "installer"
if (Test-Path $InstallerDir) {
    foreach ($name in @("install.ps1", "uninstall.ps1", "README.md")) {
        $src = Join-Path $InstallerDir $name
        if (Test-Path $src) {
            Copy-Item $src (Join-Path $DistDir $name) -Force
            Write-Host "  + installer\$name"
        }
    }
}

# ---------------------------------------------------------------- 6. 自检 + 打包
Write-Step "6/6 产物自检 + 压缩 + 校验"
$proc = Start-Process -FilePath $ExePath -ArgumentList "--selftest" -PassThru -Wait -WindowStyle Hidden
if ($proc.ExitCode -ne 0) { Fail "打包后的 LogicLab.exe --selftest 失败（退出码 $($proc.ExitCode)）" }
Write-Host "打包 exe 自检通过（退出码 0）" -ForegroundColor Green

$ZipName = "LogicLab-$Version-win64.zip"
$ZipPath = Join-Path $Root "dist\$ZipName"
Remove-Item $ZipPath -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $DistDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal
$Hash = (Get-FileHash $ZipPath -Algorithm SHA256).Hash
$ShaPath = "$ZipPath.sha256"
"$Hash  $ZipName" | Set-Content -Path $ShaPath -Encoding ascii

Write-Host ""
Write-Host "发布包: $ZipPath" -ForegroundColor Green
Write-Host "SHA256: $Hash" -ForegroundColor Green
Write-Host "校验文件: $ShaPath" -ForegroundColor Green
Write-Host ""
Write-Host "LogicLab $Version 发布构建完成。" -ForegroundColor Green
if ($script:TranscriptStarted) { try { Stop-Transcript | Out-Null } catch { } }
exit 0
