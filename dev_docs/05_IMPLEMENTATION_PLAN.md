# 05 — Phased Implementation Plan

Execute milestones strictly in order. Every milestone has a concrete **Exit Gate** that must pass green before moving to the next milestone.

---

## Slice 1 — Core Studio + "Crow in the Saloon" (Pure 3D Animation)

### M0: Bootstrap Proof & Phase 0 Contracts
**Goal:** Prove the full local stack works end-to-end before building complex UI or saloon assets.
- **Deliverables:**
  - `backend/` (Python FastAPI + Uvicorn + Pydantic v2 models matching `01_DATA_CONTRACTS.md` + SQLite `studio.db` job queue + config loader reading `config/studio.defaults.json`).
  - `frontend/` (React 19 + TypeScript + Vite + Tailwind + shared TS types matching `01_DATA_CONTRACTS.md`).
  - `backend/workers/blender_backend.py` executing `J:\Blender\blender.exe --background --python-exit-code 1` + `ffmpeg` short-GOP proxy encoder (`-g 6`).
  - `backend/workers/agy_worker.py` wrapping `agy -p ... --output-format json` (with a deterministic mock-agent mode `--mock-agent` for automated unit/integration tests so CI never spends Pro quota!).
  - `tools/verify.ps1` running backend `pytest`, frontend `tsc --noEmit` + `npm run build`, and a 12-frame Blender headless + `ffmpeg` smoke render.
- **Exit Gate:** `tools/verify.ps1` exits `0` (all tests pass, Blender renders a 12-frame proof cube to `proxy_blocking.mp4`, `ffprobe` confirms `960x540 @ 24fps`).

### M1: Project Store, Plugin Discovery & Async Job Queue
**Goal:** Working local project CRUD, live WebSocket job queue with strict per-target FIFO locking, and live `cgi-studio-kit` plugin discovery.
- **Deliverables:**
  - REST + WebSocket API: create/open project in `~/CGIProjects/<slug>/`, list/update scenes & shots, enqueue jobs, cancel jobs, stream stdout/progress.
  - `PluginDiscoveryService` scanning `cgi-studio-kit/blender_addons/*/manifest.json` (validating against `plugin-manifest.schema.json`) and exposing `GET /api/plugins`.
  - Concurrency tests proving: (a) two jobs for `shot:shot_01` run strictly FIFO, (b) an `agy` job for `shot:shot_02` runs concurrently while Blender renders `shot:shot_01`, (c) only 1 GPU render runs at a time.
- **Exit Gate:** `pytest` concurrency/queue/plugin-discovery suite passes green; `GET /api/plugins` returns `cgi_studio_cinematography` with all 4 operations.

### M2: 3D Model View & Vertical Slice Assets ("Saloon" + "Cowboy Crow")
**Goal:** Build and inspect the two hero 3D assets of "Crow in the Saloon" in CGIStudio's 3D Model View.
- **Deliverables:**
  - Frontend **Model View** (`Three.js` / `@react-three/fiber`): `.glb` loader, orbit/pan/zoom, camera presets, wireframe toggle, **skeleton/armature helper toggle**, turntable spin, studio/warm lighting toggle, model stats, and **3D Viewport Snapshot + Draw Annotation** submitter.
  - Project seeder creating `~/CGIProjects/crow-in-the-saloon/` with deterministic Blender 5.2 scripts:
    1. `assets/saloon_interior/build_saloon_interior.py` → `.blend` + `.glb` (planked floor, batwing swinging doors with hinges, bar counter, stools, tables/chairs, hanging oil lanterns, shelves/bottles, dusty rafters).
    2. `assets/cowboy_crow/build_cowboy_crow.py` → `.blend` + `.glb` (articulated bipedal crow with stylized beak, head/neck, wide-brim cowboy hat, bandana, duster coat/vest, wing-arms with talon hands, boots with spurs, tail feathers, and a clean named Blender `Armature`!).
- **Exit Gate:** Both assets build headlessly in Blender 5.2 (`--python-exit-code 1`), export non-empty `.glb` files, and load cleanly in Model View with visible bones and zero console errors.

### M3: NLE View, Multi-Row Timeline & 5-Shot "Crow in the Saloon" Blocking Render
**Goal:** Watch all 5 shots assembled in the NLE with dedicated Scenes, Shots, Video, Annotations, and Audio rows, scrub frame-by-frame, and export MP4.
- **Deliverables:**
  - 5 deterministic shot scripts (`shots/shot_01`..`shot_05`) + `shot.json` specs per `06_VERTICAL_SLICE_CROW_SALOON.md`, all using `cgi_studio_cinematography`.
  - Frontend **NLE View**:
    - Seamless stitched or shot-chained `<video>` playback with `Space` play/pause, `←`/`→` exact ±1 frame step, `↑`/`↓` prev/next shot, and timecode (`MM:SS:FF` + shot frame).
    - Separate timeline rows: **Scenes**, **Shots** (with status/tier badges & re-render button), **Video** (thumbnails + progress overlay), **Annotations** (frame pins), **Audio** (empty placeholder track ready for M6).
  - `POST /api/projects/{id}/export` stitching all 5 shots via `ffmpeg` into `exports/*.mp4` + download/open-folder action.
- **Exit Gate:** All 5 shots render `540p` blocking proxies on GTX 1660 Ti, play sequentially in the NLE with exact frame-stepping, and export a verified 5-shot MP4 (`ffprobe` valid).

### M4: Pause/Draw Annotation Overlay, Plugin Picker & Live `agy` CLI Directing Loop
**Goal:** Complete the signature CGIStudio workflow—pause anywhere, draw lines/arrows, type direction, tag plugins, queue multiple notes while rendering runs, and watch shots update live.
- **Deliverables:**
  - Transparent HTML5 Canvas annotation overlay directly over the paused NLE video (pen, arrow, box, circle, color picker, undo/clear) normalizing coordinates `[0..1]`.
  - Backend frame extractor + Pillow stroke compositor producing `clean_frame.png` + `annotated_frame.png` + `packet.json`.
  - Plugin multi-select tag picker populated live from `GET /api/plugins`, plus **"Also Author/Revise Plugin"** toggle.
  - Real `agy -p` integration (`agy_worker.py`) invoking `cgi-direct` with `annotated_frame.png` + `packet.json`, automatically chaining `render_shot` (`blocking`) upon completion, and pushing `shot_updated` over WebSocket.
  - Right-dock **Queue & Logs** drawer + **Director Chat** tab.
- **Exit Gate:** With `agy` authenticated, user pauses Shot 03, draws a rim-light arrow, selects `cgi_studio_cinematography`, queues it, immediately scrubs to Shot 01 and queues a second annotation—both execute cleanly without blocking the UI, re-render proxies, and refresh live in the NLE.

### M5: Homebrew Plugin Authoring from Chat/Annotation (Slice 1 Completion)
**Goal:** Prove end-to-end homebrew plugin creation and revision straight from CGIStudio into `cgi-studio-kit`.
- **Deliverables:**
  - `agent_author_plugin` job flow invoking `cgi-author-plugin` skill targeting `C:\Users\Michael\Documents\00 - apps\cgi-studio-kit\blender_addons\`.
  - Automatic post-authoring headless Blender smoke test + manifest validation before refreshing `GET /api/plugins` over WebSocket.
  - Right-dock **Plugins** tab listing all installed kit plugins with operations, schema preview, and **"Revise Plugin"** button.
  - Vertical Slice validation test: ask the agent from chat to author a reusable `western_dust_motes` (sunlit floating dust particles) or `crow_walk_cycle` plugin, confirm it appears in the UI picker, applies cleanly to Shot 01/02, and loads manually in Blender.
- **Exit Gate:** New homebrew plugin passes headless Blender smoke test, appears automatically in CGIStudio's annotation plugin picker, renders visibly in Shot 01, and is cleanly committable in `cgi-studio-kit`.

---

## Slice 2 — Audio Intelligence, Beat-Sync & Voice Notes

### M6: Audio Waveforms, Beat/Onset Analysis & Local Voice Dictation
- Import WAV/MP3 tracks onto the NLE **Audio** row with crisp canvas waveform rendering + vertical beat/downbeat tick overlays.
- Offline Python analyzer generating `audio/<track_id>.analysis.json` (BPM, beats, downbeats, onsets, 24fps RMS/bass/mid/high energy) injected into `packet.json` (`audio_beat_context`) so the agent can sync cuts, lantern flickers, and crow footsteps to exact music beats.
- In-NLE **Record Voice Note** button (`MediaRecorder`) transcribed locally via `whisper.cpp` (`whisper-cli.exe`) into `voice_transcript` before dispatching to `agy` CLI.
- Mix audio tracks into `ffmpeg` MP4 export.

---

## Slice 3 — Multi-Engine (Godot 4.7) & 1080p/4K Mastering

### M7: Lookdev & Final 1080p/4K Render Queue + AgX Grading Presets
- Batch **"Render All Shots (Lookdev 720p / Final 1080p / Final 4K)"** queue with resumable PNG frames, content-hash skip, ETA estimator, and VRAM-safe single-GPU scheduling.
- Compositor presets (Western warm/cool split, subtle lantern bloom/halation, optional film grain) managed via `cgi_studio_cinematography`.

### M8: Godot 4.7 Movie Maker Stage Adapter (`GodotBackend`)
- Implement `backend/workers/godot_backend.py` importing Blender `.glb` assets into a lightweight Godot 4.7 Forward Plus stage project and rendering deterministic sequences via `C:\Tools\Godot\Godot_console.exe --write-movie ... --fixed-fps 24`.
- Allow per-shot backend selection (`blender` vs `godot`) right in the NLE Shot Inspector and register Godot plugins in `cgi-studio-kit/godot_plugins/`.
