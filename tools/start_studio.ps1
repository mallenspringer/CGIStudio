$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo "backend\.venv\Scripts\python.exe"

Write-Output "Starting CGIStudio backend (http://127.0.0.1:8420) and frontend (http://127.0.0.1:5173)..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$repo\backend'; & '$py' -m uvicorn app.main:app --host 127.0.0.1 --port 8420 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$repo\frontend'; npm run dev"
Write-Output "Open http://127.0.0.1:5173 in your browser."
