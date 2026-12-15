param(
    [string]$Title = "会议纪要",
    [string]$Out = "C:\code\AI_meeting\_bench\window.png"
)

Add-Type -AssemblyName System.Drawing
try {
    Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class DpiAware{[DllImport("user32.dll")]public static extern bool SetProcessDPIAware();}'
    [void][DpiAware]::SetProcessDPIAware()
} catch { }
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class WinCap {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int max);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
}
"@

$script:found = [IntPtr]::Zero
$script:bestArea = 0
$callback = [WinCap+EnumWindowsProc]{
    param($hWnd, $lParam)
    if (-not [WinCap]::IsWindowVisible($hWnd)) { return $true }
    $sb = New-Object System.Text.StringBuilder 512
    [void][WinCap]::GetWindowText($hWnd, $sb, 512)
    $text = $sb.ToString()
    if ($text -like "*$Title*") {
        $rect = New-Object WinCap+RECT
        [void][WinCap]::GetWindowRect($hWnd, [ref]$rect)
        $area = ($rect.Right - $rect.Left) * ($rect.Bottom - $rect.Top)
        if ($area -gt $script:bestArea) {
            $script:bestArea = $area
            $script:found = $hWnd
        }
    }
    return $true
}
[void][WinCap]::EnumWindows($callback, [IntPtr]::Zero)
if ($script:found -eq [IntPtr]::Zero) { Write-Error "window not found: $Title"; exit 1 }

$rect = New-Object WinCap+RECT
[void][WinCap]::GetWindowRect($script:found, [ref]$rect)
$w = $rect.Right - $rect.Left
$h = $rect.Bottom - $rect.Top
$bmp = New-Object System.Drawing.Bitmap($w, $h)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
[void][WinCap]::PrintWindow($script:found, $hdc, 2)
$g.ReleaseHdc($hdc)
$g.Dispose()
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
Write-Output "$Out ${w}x${h}"