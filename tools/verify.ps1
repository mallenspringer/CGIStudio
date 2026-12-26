$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo "backend\.venv\Scripts\python.exe"
$blender = "J:\Blender\blender.exe"

Write-Output "=== M0 Step 1: Toolchain Checks ==="
if (-not (Test-Path $py)) { throw "Missing backend venv python: $py" }
if (-not (Test-Path $blender)) { throw "Missing Blender executable: $blender" }
foreach ($tool in @("ffmpeg", "ffprobe", "npm")) {
  if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
    throw "Required tool not found on PATH: $tool"
  }
}
Write-Output "Toolchain OK"

Write-Output "=== M0 Step 2: Backend pytest ==="
Push-Location (Join-Path $repo "backend")
try {
  & $py -m pytest tests -v
  if ($LASTEXITCODE -ne 0) { throw "Backend pytest failed ($LASTEXITCODE)" }
} finally {
  Pop-Location
}

Write-Output "=== M0 Step 3: Frontend tsc + build ==="
Push-Location (Join-Path $repo "frontend")
try {
  npx tsc --noEmit
  if ($LASTEXITCODE -ne 0) { throw "Frontend tsc failed ($LASTEXITCODE)" }
  npm run build
  if ($LASTEXITCODE -ne 0) { throw "Frontend vite build failed ($LASTEXITCODE)" }
} finally {
  Pop-Location
}

Write-Output "=== M0 Step 4: 12-Frame Blender Headless + ffmpeg Proxy Smoke Render ==="
$smokeDir = Join-Path $repo "tmp\m0_smoke"
if (Test-Path $smokeDir) { Remove-Item -Recurse -Force $smokeDir }
New-Item -ItemType Directory -Force -Path $smokeDir | Out-Null

$smokeScript = @"
import sys
import threading
from pathlib import Path

repo = Path(r"$repo")
sys.path.insert(0, str(repo / "backend"))

from app.config import load_studio_config
from app.workers.blender_backend import BlenderBackend, probe_video

cfg = load_studio_config(repo)
tier = cfg.render_tiers["blocking"]
backend = BlenderBackend(cfg.paths.blender_exe, cfg.paths.ffmpeg_exe, cfg.paths.ffprobe_exe, project_root=repo)

smoke_dir = repo / "tmp" / "m0_smoke"
frames_dir = smoke_dir / "frames"
out_mp4 = smoke_dir / "proxy_blocking.mp4"

res = backend.render_script_to_proxy(
    script_path=repo / "backend" / "scripts" / "m0_smoke_cube.py",
    tier=tier,
    frames_dir=frames_dir,
    out_mp4=out_mp4,
    kit_root=Path(cfg.paths.cgi_studio_kit_root),
    total_frames=12,
    progress_cb=lambda p, line: print(f"[{int(p*100):3d}%] {line}") if ("Fra:" in line or "Encoded" in line or "M0_SMOKE" in line) else None,
    cancel_event=threading.Event(),
    extra_args=["--frames", "12"],
)
assert res.succeeded, f"Smoke render failed: {res.error}"
assert res.frame_count == 12, f"Expected 12 frames, got {res.frame_count}"

meta = probe_video(out_mp4, cfg.paths.ffprobe_exe)
stream = meta["streams"][0]
print("FFPROBE_STREAM:", stream)
assert stream["width"] == 960, stream
assert stream["height"] == 540, stream
assert stream["codec_name"] == "h264", stream
assert stream["avg_frame_rate"] == "24/1", stream
assert str(stream["nb_read_frames"]) == "12", stream
print("SMOKE_PROXY_VERIFIED:", out_mp4)
"@

$smokePy = Join-Path $smokeDir "run_smoke.py"
Set-Content -Path $smokePy -Value $smokeScript -Encoding UTF8
& $py $smokePy
if ($LASTEXITCODE -ne 0) { throw "Blender smoke render/verify failed ($LASTEXITCODE)" }

Write-Output "M0_VERIFY_PASSED"
exit 0
