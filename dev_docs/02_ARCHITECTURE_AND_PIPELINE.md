# 02 — System Architecture & Execution Pipeline

## 1. High-Level Topology

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  FRONTEND — React 19 + TypeScript + Vite (http://127.0.0.1:5173)          │
│  ┌──────────────────────┐  ┌────────────────────────────────────────────┐ │
│  │ 3D Model View        │  │ NLE & Director Workspace                   │ │
│  │ (Three.js / R3F GLB  │  │ • Video Player + Canvas Annotation Overlay │ │
│  │  orbit, wireframe,   │  │ • Voice Note Recorder + Plugin Tag Picker  │ │
│  │  turntable, rig)     │  │ • Multi-Row Timeline (Scenes/Shots/Video/  │ │
│  └──────────────────────┘  │   Annotations/Audio Waveforms)             │ │
│  ┌──────────────────────┐  │ • Director Chat & Homebrew Plugin Drawer   │ │
│  │ Live Job Queue Panel │  └────────────────────────────────────────────┘ │
└──────────────▲──────────────────────────────────────────┬──────────────────┘
               │ WebSocket (job progress, log stream,     │ REST API
               │ refreshed proxy URLs, plugin catalog)    ▼
┌──────────────┴─────────────────────────────────────────────────────────────┐
│  LOCAL DAEMON — Python FastAPI (http://127.0.0.1:8420)                     │
│  • Project & Scene/Shot Service (reads/writes ~/CGIProjects/<slug>/)       │
│  • Plugin Discovery Service (scans cgi-studio-kit/*/manifest.json)         │
│  • SQLite Async Job Queue (strict per-target FIFO lock + cancellation)     │
│  • Local Static Media Server (range-request MP4 streaming + GLB + PNG)     │
│                                                                            │
│  ┌───────────────────┐  ┌──────────────────────────┐  ┌─────────────────┐ │
│  │ Agent Worker      │  │ Pluggable Render Worker  │  │ Media/Audio     │ │
│  │ spawns `agy -p`   │  │ • BlenderBackend (5.2)   │  │ • ffmpeg proxy  │ │
│  │ (Pro plan CLI)    │  │ • GodotBackend (Phase 4) │  │ • ffmpeg MP4    │ │
│  │ w/ frame PNG +    │  │ parses `Fra:X` progress  │  │ • librosa beats │ │
│  │ packet.json       │  │ writes PNG seq + GLB     │  │ • whisper.cpp   │ │
│  └───────────────────┘  └──────────────────────────┘  └─────────────────┘ │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. End-to-End Annotation Loop (Zero UI Blocking)

1. Director scrubs NLE to `Shot 03`, frame `42`, hits **Pause**, draws a red arrow on the frame, types/dictates *"Raise the lantern rim light along his beak and slow the hat tilt"*, checks plugin `cgi_studio_cinematography`, and clicks **Queue Note**.
2. Frontend POSTs stroke data + instruction + optional audio blob to `POST /api/projects/{id}/annotations`.
3. Backend immediately:
   - Uses `ffmpeg` to extract clean `frame_0042.png` (or accepts exact frame snapshot) and Pillow to composite drawn strokes → `annotated_frame.png`.
   - Writes `packet.json` and enqueues `agent_annotate` (tagged `target_key = "shot:shot_03"`).
   - Returns `202 Accepted` in `<200ms` so the director keeps scrubbing `Shot 04` & `Shot 05` immediately.
4. **Agent Worker** picks up `agent_annotate`:
   - Builds a structured prompt referencing `cgi-direct` skill, `packet.json`, `annotated_frame.png`, target `shot.json` + `render_shot_03.py`, and each selected plugin's `AGENT_API.md`.
   - Invokes verified `agy` CLI (`v1.6.4`, `C:\Users\Michael\AppData\Local\agy\bin\agy.exe`) via `subprocess.Popen(..., shell=False)` with:
     - `cwd=<local_project_root>`
     - `--add-dir "C:\Users\Michael\Documents\00 - apps\cgi-studio-kit"` (grants workspace access to shared plugins/docs in the same turn)
     - `-p "<prompt>"`
     - `--output-format stream-json` (live NDJSON progress/tool streaming to Queue WebSocket)
     - `--mode accept-edits` (or `--dangerously-skip-permissions` when running unattended renders)
     - `--print-timeout 600s` (prevents hung agent processes)
     - `--conversation <id>` (for multi-turn Director Chat continuity)
   - Streams agent logs over WebSocket to the Queue Drawer.
   - Upon success, automatically enqueues `render_shot` (`tier = blocking`, `target_key = "shot:shot_03"`).
5. **Blender Render Worker** picks up `render_shot`:
   - Runs `J:\Blender\blender.exe --background --python-exit-code 1 --python render_shot_03.py -- --tier blocking --kit <kit_path>`.
   - Parses Blender stdout (`Fra:12 Mem:...`) into real-time `0..100%` WebSocket progress events.
   - Encodes PNG frames via `ffmpeg` (`-g 6 -keyint_min 6 -sc_threshold 0 -pix_fmt yuv420p -movflags +faststart`) into `proxy_blocking.mp4` with a cache-busting revision hash.
6. Frontend receives `shot_updated` WebSocket event and hot-swaps Shot 03's `<video>` source in the NLE without losing the user's current playhead position on Shot 05!

---

## 3. Concurrency & GPU Resource Arbitration
- **GPU Render Lock:** Only **1 Blender/Godot render process** runs at a time so the 6 GB GTX 1660 Ti never OOMs from competing renders.
- **Agent vs. Render Parallelism:** An `agy` CLI job editing `shot_04` **CAN** run concurrently with Blender rendering `shot_03`! Only jobs sharing the same `target_key` (`shot:shot_03`) serialize strictly FIFO.
- **Job Cancellation:** Any `queued` or `running` job can be canceled from the Queue Drawer (cleanly terminating the subprocess tree on Windows via `taskkill /T /F` if needed).

---

## 4. Security & Local-Only Hygiene
- Backend binds strictly to `127.0.0.1:8420` (loopback only, no LAN exposure).
- File-serving endpoints validate resolved paths strictly inside the active project root or `cgi-studio-kit` (zero path-traversal surface).
- `agy` CLI never receives raw shell concatenation—always pass argument arrays (`subprocess.Popen([...], shell=False)`).
