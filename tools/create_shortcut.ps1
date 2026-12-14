param(
    [Parameter(Mandatory = $true)][string]$Target,
    [Parameter(Mandatory = $true)][string]$Icon,
    [string]$Name = "AI会议纪要",
    [string]$WorkingDirectory = ""
)

$desktop = [Environment]::GetFolderPath("Desktop")
$linkPath = Join-Path $desktop "$Name.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($linkPath)
$shortcut.TargetPath = $Target
$shortcut.IconLocation = "$Icon,0"
$shortcut.Description = "会议录音、离线转写与会议纪要客户端"
if ($WorkingDirectory) { $shortcut.WorkingDirectory = $WorkingDirectory }
else { $shortcut.WorkingDirectory = Split-Path -Parent $Target }
$shortcut.WindowStyle = 1
$shortcut.Save()

Write-Host "已创建桌面快捷方式：$linkPath"
Write-Host "  目标：$Target"
Write-Host "  图标：$Icon"