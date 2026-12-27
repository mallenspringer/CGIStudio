$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$scriptPath = Join-Path $repo "tools\start_studio.ps1"
$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "CGIStudio.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$scriptPath`""
$shortcut.WorkingDirectory = $repo
$shortcut.Description = "Launch CGIStudio backend, frontend, and browser UI"
$shortcut.IconLocation = "$env:SystemRoot\System32\imageres.dll,18"
$shortcut.Save()

Write-Output "Created Desktop shortcut: $shortcutPath"
