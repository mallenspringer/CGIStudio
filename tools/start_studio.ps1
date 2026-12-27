param(
  [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo "backend\.venv\Scripts\python.exe"
$backendHost = "127.0.0.1"
$backendPort = 8420
$frontendPort = 5173
$frontendUrl = "http://$backendHost`:$frontendPort"

function Test-PortOpen {
  param([string]$HostName, [int]$Port)
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $iar = $client.BeginConnect($HostName, $Port, $null, $null)
    $ok = $iar.AsyncWaitHandle.WaitOne(250, $false)
    if ($ok -and $client.Connected) {
      $client.EndConnect($iar)
      $client.Close()
      return $true
    }
    $client.Close()
    return $false
  } catch {
    return $false
  }
}

if (-not (Test-PortOpen -HostName $backendHost -Port $backendPort)) {
  Write-Output "Starting CGIStudio backend (http://$backendHost`:$backendPort)..."
  $backendCmd = "`$Host.UI.RawUI.WindowTitle = 'CGIStudio Backend ($backendPort)'; Set-Location '$repo\backend'; & '$py' -m uvicorn app.main:app --host $backendHost --port $backendPort --reload"
  Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $backendCmd | Out-Null
} else {
  Write-Output "CGIStudio backend already running on port $backendPort."
}

if (-not (Test-PortOpen -HostName $backendHost -Port $frontendPort)) {
  Write-Output "Starting CGIStudio frontend ($frontendUrl)..."
  $frontendCmd = "`$Host.UI.RawUI.WindowTitle = 'CGIStudio Frontend ($frontendPort)'; Set-Location '$repo\frontend'; npm run dev -- --host $backendHost --port $frontendPort"
  Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $frontendCmd | Out-Null
} else {
  Write-Output "CGIStudio frontend already running on port $frontendPort."
}

if (-not $NoBrowser) {
  Write-Output "Waiting for frontend at $frontendUrl..."
  $deadline = (Get-Date).AddSeconds(20)
  while ((Get-Date) -lt $deadline) {
    if (Test-PortOpen -HostName $backendHost -Port $frontendPort) {
      break
    }
    Start-Sleep -Milliseconds 300
  }
  Start-Sleep -Milliseconds 400
  Write-Output "Opening $frontendUrl in your default browser..."
  Start-Process $frontendUrl
}
