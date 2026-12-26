# 04 — Render, Engine Adapter & Audio Pipeline Specification

## 1. Pluggable `RenderBackend` Interface
All rendering flows through one clean Python abstract interface (`backend/workers/render_backend.py`) so Blender 5.2 ships in Slice 1 and Godot 4.7 plugs in cleanly in Phase 4 without touching the UI or job queue:

```python
class RenderBackend(Protocol):
    name: str  # "blender" | "godot"
    def build_asset(self, asset: AssetSpec, kit_root: Path, log_cb: Callable[[str], None]) -> AssetBuildResult: ...
    def render_shot(
        self,
        shot: ShotSpec,
        tier: RenderTierConfig,
        kit_root: Path,
        progress_cb: Callable[[float, str], None],
        cancel_event: threading.Event,
    ) -> ShotRenderResult: ...
```

---

## 2. Blender 5.2.3 LTS Backend (`BlenderBackend`)

### Asset Build Contract (`build_<asset_id>.py`)
- Executed via:
  ```powershell
  J:\Blender\blender.exe --background --python-exit-code 1 --python build_cowboy_crow.py -- --out-blend cowboy_crow.blend --out-glb cowboy_crow.glb --kit "C:\Users\Michael\Documents\00 - apps\cgi-studio-kit"
  ```
- Responsibilities:
  1. Clear default startup scene cleanly (`bpy.ops.wm.read_factory_settings(use_empty=True)`).
  2. Procedurally construct geometry, materials, UVs, and (for characters) a clean named `Armature` rig + pose library / shape keys.
  3. Save `<asset_id>.blend` (source of truth for shots to link/append from).
  4. Export `<asset_id>.glb` (`export_format='GLB'`, `export_skins=True`, `export_yup=True`) for Three.js Model View inspection.

### Shot Render Contract (`render_<shot_id>.py`)
- Executed via:
  ```powershell
  J:\Blender\blender.exe --background --python-exit-code 1 --python render_shot_01.py -- --shot shot.json --tier-config tier.json --frames-dir frames/blocking --kit "C:\Users\Michael\Documents\00 - apps\cgi-studio-kit"
  ```
- Responsibilities:
  1. Append/link required assets (`saloon_interior.blend`, `cowboy_crow.blend`) cleanly.
  2. Apply camera rig, blocking/animation keyframes, and any `plugin_invocations` from `cgi-studio-kit/blender_addons/`.
  3. Apply `tier.json` overrides (`width`, `height`, `fps`, `engine`, `samples`, `enable_volumetrics`, `enable_compositor`, `cycles_device = CUDA` + `use_denoising = True` for Cycles tiers).
  4. Render PNG frame sequence `frame_0001.png .. frame_NNNN.png`.
- **Progress Parsing:** Worker reads Blender stdout line-by-line matching `Fra:(\d+)` and emits `progress = (frame - frame_start + 1) / total_frames` over WebSocket.

### Proxy & Final MP4 Encoding (`ffmpeg`)
- **NLE Proxy MP4 (short-GOP for exact frame-stepping):**
  ```powershell
  ffmpeg -y -framerate 24 -i frames/blocking/frame_%04d.png -c:v libx264 -preset veryfast -crf 21 -g 6 -keyint_min 6 -sc_threshold 0 -pix_fmt yuv420p -movflags +faststart proxy_blocking.mp4
  ```
- **Project Assembly Export (`Export MP4`):**
  1. Concatenate ordered shot clips matching the requested tier (`blocking`, `lookdev`, `final_1080p`, or `final_4k`) via `ffmpeg` concat demuxer/filtergraph (normalizing resolution & framerate if mixed tiers exist).
  2. Mix active audio tracks (Slice 2) with `-c:a aac -b:a 192k`.
  3. Write to `exports/<project_slug>_<tier>_<timestamp>.mp4` and verify via `ffprobe` (`duration > 0`, expected dimensions & stream count).

---

## 3. GTX 1660 Ti (6 GB VRAM) Safety Rules
- **Single GPU Render Slot:** Job queue enforces max 1 concurrent `render_shot` or `build_asset` job.
- **Content-Hash Caching:** Before rendering a shot, compute SHA-256 over `shot.json` + `render_<shot_id>.py` + referenced asset hashes + tier config. Skip unchanged shots during batch/export runs unless user clicks **Force Re-render**.
- **Resumable PNG Sequences:** Rendering PNGs instead of direct AVI/MP4 guarantees a canceled/crashed 4K render never wastes prior completed frames.

---

## 4. Audio & Voice Transcription Pipeline (Slice 2 — M6)
- **Waveform & Beat Analysis:** Python worker extracts mono PCM via `ffmpeg` and computes `audio/<track_id>.analysis.json`:
  - Downsampled waveform peaks (e.g., 100 peaks/sec) for crisp NLE canvas rendering.
  - `bpm`, `beats_sec`, `downbeats_sec`, `onsets_sec`, and 24fps RMS/bass/mid/high energy curves (using `librosa` or `scipy` DSP fallback if Python 3.14 wheel availability dictates a dedicated Python 3.12 venv).
  - Shot scripts read `audio_analysis.json` directly so the agent can snap animation keyframes, cuts, or lantern flickers to exact beat frame numbers (`round(beat_sec * fps)`).
- **Local Voice Transcription:** Prefer standalone native **`whisper.cpp` (`whisper-cli.exe`)** with `ggml-base.en.bin` (or `small.en`) over PyTorch-heavy Python packages—avoids Python 3.14 wheel conflicts, runs in `<2s` for a 10-second director note, and consumes zero API quota.

---

## 5. Future Godot 4.7 Backend (`GodotBackend`, Phase 4 — M8)
- Reuses `C:\Tools\Godot\Godot_console.exe --write-movie <out.png> --fixed-fps 24 --quit-after <frames>` to capture deterministic 1080p/4K sequences from imported Blender `.glb` assets + Godot 4.7 Forward Plus lighting/volumetrics/particles.
- Shares the exact same `shot.json`, NLE timeline, annotation queue, and `ffmpeg` assembly pipeline.
