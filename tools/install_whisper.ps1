$ErrorActionPreference = "Stop"

# Opt-in installer for local whisper.cpp (whisper-cli.exe) and ggml-base.en.bin
# Zero API keys, 100% offline local voice note transcription for CGIStudio (M6).

$repo = Split-Path -Parent $PSScriptRoot
$whisperDir = Join-Path $repo "tools\whisper"
$localConfigPath = Join-Path $repo "config\studio.local.json"
$modelPath = Join-Path $whisperDir "ggml-base.en.bin"
$zipPath = Join-Path $whisperDir "whisper-bin-x64.zip"

New-Item -ItemType Directory -Force -Path $whisperDir | Out-Null

Write-Output "=== CGIStudio: Installing local whisper.cpp ==="

# 1. Fetch latest whisper.cpp release metadata from GitHub
Write-Output "Checking latest whisper.cpp release..."
$release = Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/whisper.cpp/releases/latest" -Headers @{ "User-Agent" = "CGIStudio-Installer" }
$asset = $release.assets | Where-Object { $_.name -eq "whisper-bin-x64.zip" } | Select-Object -First 1
if (-not $asset) {
  throw "Could not find whisper-bin-x64.zip in latest whisper.cpp release ($($release.tag_name))."
}

Write-Output "Downloading $($asset.name) ($($release.tag_name))..."
Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zipPath -UseBasicParsing
Expand-Archive -Path $zipPath -DestinationPath $whisperDir -Force
Remove-Item -Force $zipPath

$cliExe = Get-ChildItem -Path $whisperDir -Recurse -Filter "whisper-cli.exe" | Select-Object -First 1
if (-not $cliExe) {
  throw "whisper-cli.exe not found after extracting whisper-bin-x64.zip."
}
Write-Output "Installed whisper-cli.exe at: $($cliExe.FullName)"

# 2. Download ggml-base.en.bin from HuggingFace
if (-not (Test-Path $modelPath)) {
  Write-Output "Downloading ggml-base.en.bin (~148 MB)..."
  $modelUrl = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin"
  Invoke-WebRequest -Uri $modelUrl -OutFile $modelPath -UseBasicParsing
}
Write-Output "Model ready at: $modelPath"

# 3. Update config/studio.local.json without clobbering existing keys
$cfg = @{}
if (Test-Path $localConfigPath) {
  $raw = Get-Content -Path $localConfigPath -Raw | ConvertFrom-Json
  foreach ($prop in $raw.PSObject.Properties) {
    $cfg[$prop.Name] = $prop.Value
  }
}
if (-not $cfg.ContainsKey("paths")) {
  $cfg["paths"] = @{}
}
$pathsObj = @{}
if ($cfg["paths"] -is [hashtable]) {
  $pathsObj = $cfg["paths"]
} else {
  foreach ($prop in $cfg["paths"].PSObject.Properties) {
    $pathsObj[$prop.Name] = $prop.Value
  }
}
$pathsObj["whisper_cli_exe"] = $cliExe.FullName
$pathsObj["whisper_model_path"] = $modelPath
$cfg["paths"] = $pathsObj

$cfg | ConvertTo-Json -Depth 10 | Set-Content -Path $localConfigPath -Encoding UTF8
Write-Output "Updated $localConfigPath"
Write-Output "Done! Restart CGIStudio daemon to pick up local whisper.cpp."
