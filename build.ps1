param(
    [string]$Python = "$PSScriptRoot\.venv\Scripts\python.exe",
    [string]$Name = "AI会议纪要",
    [switch]$Clean,
    [switch]$Shortcut
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $root

if (-not (Test-Path $Python)) {
    throw "找不到虚拟环境，请先执行： python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt"
}

Write-Host "[1/4] 生成图标资源"
& $Python tools\make_icon.py | Out-Null

Write-Host "[2/4] 运行测试"
& $Python -m unittest discover -s tests 2>&1 | Select-Object -Last 3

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
& $Python @pyiArgs

$exe = Join-Path $root "dist\$Name\$Name.exe"
if (-not (Test-Path $exe)) { throw "打包失败：未找到 $exe" }

Write-Host "[4/4] 关联数据目录（模型与会议记录复用工程目录，避免重复占用空间）"
$distDir = Join-Path $root "dist\$Name"
foreach ($link in @("models", "data")) {
    $target = Join-Path $root $link
    $point = Join-Path $distDir $link
    if ((Test-Path $target) -and -not (Test-Path $point)) {
        New-Item -ItemType Junction -Path $point -Target $target | Out-Null
        Write-Host "  已创建链接 $point -> $target"
    }
}

if ($Shortcut) {
    & "$PSScriptRoot\create_shortcut.ps1" -Target $exe -Icon (Join-Path $root "assets\app.ico") -Name $Name
}

Write-Host ""
Write-Host "打包完成：$exe"
$sizeMb = [math]::Round(((Get-ChildItem $distDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))
Write-Host "可执行文件大小：$sizeMb MB"