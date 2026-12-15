param(
    [string]$Python = "",
    [string]$Name = "AI会议纪要",
    [switch]$Clean,
    [switch]$Shortcut
)

$ErrorActionPreference = "Continue"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $root) { $root = (Get-Location).Path }
Set-Location $root

if (-not $Python) { $Python = Join-Path $root ".venv\Scripts\python.exe" }
if (-not (Test-Path $Python)) {
    throw "找不到虚拟环境：$Python`n请先执行： python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt"
}

Write-Host "[1/4] 生成图标资源"
$iconOut = & $Python (Join-Path $root "tools\make_icon.py") 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) { throw "图标生成失败：$iconOut" }

Write-Host "[2/4] 运行测试"
$testOut = & $Python -W ignore -m unittest discover -s (Join-Path $root "tests") 2>&1 | Out-String
$testLines = $testOut -split "`r?`n" | Where-Object { $_ -match "Ran \d+ test|^OK|FAILED|^ERROR" }
$testLines | ForEach-Object { Write-Host "  $_" }
if ($testOut -match "FAILED|^ERROR" -or $testOut -notmatch "OK") {
    Write-Host $testOut
    throw "单元测试未通过，已中止打包"
}

Write-Host "[3/4] PyInstaller 打包（首次打包需要几分钟）"
$pyiArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--windowed",
    "--onedir",
    "--name", $Name,
    "--icon", "assets\app.ico",
    "--add-data", "assets;assets",
    "--collect-all", "faster_whisper",
    "--collect-all", "ctranslate2",
    "--collect-all", "tokenizers",
    "--collect-all", "onnxruntime",
    "--collect-all", "av",
    "--collect-all", "sounddevice",
    "--collect-all", "soundcard",
    "--collect-data", "jieba",
    "--collect-data", "opencc",
    "--hidden-import", "appmeeting",
    "--hidden-import", "appmeeting.ui.app",
    "--hidden-import", "appmeeting.ui.record_dialog",
    "--hidden-import", "appmeeting.ui.settings_dialog",
    "--hidden-import", "appmeeting.ui.model_dialog",
    "main.py"
)
if ($Clean) { $pyiArgs = @("-m", "PyInstaller", "--clean") + $pyiArgs[2..($pyiArgs.Count - 1)] }
$pyiOut = & $Python @pyiArgs 2>&1 | Out-String
$pyiOut -split "`r?`n" | Select-Object -Last 5 | ForEach-Object { Write-Host "  $_" }
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }

$exe = Join-Path $root ("dist\{0}\{0}.exe" -f $Name)
if (-not (Test-Path $exe)) { throw "打包失败：未找到 $exe" }

Write-Host "[4/4] 关联数据目录（模型与会议记录复用工程目录，避免重复占用空间）"
$distDir = Join-Path $root ("dist\{0}" -f $Name)
foreach ($link in @("models", "data")) {
    $target = Join-Path $root $link
    $point = Join-Path $distDir $link
    if ((Test-Path $target) -and -not (Test-Path $point)) {
        New-Item -ItemType Junction -Path $point -Target $target | Out-Null
        Write-Host "  已创建链接 $point -> $target"
    }
}

if ($Shortcut) {
    & (Join-Path $root "tools\create_shortcut.ps1") -Target $exe -Icon (Join-Path $root "assets\app.ico") -Name $Name
}

Write-Host ""
Write-Host "打包完成：$exe"
$sizeMb = [math]::Round(((Get-ChildItem $distDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))
Write-Host "可执行文件大小：$sizeMb MB"