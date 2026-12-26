# 07 — Studio Decisions & Reversible Baselines

## Confirmed Decisions (`D01`..`D12` — Owner-Approved)

| ID | Decision | Rationale |
| :--- | :--- | :--- |
| **D01** | Deterministic 3D rendering only (no diffusion/ML video generation). | Full directorial control over camera, blocking, lighting, continuity, and repeatability. |
| **D02** | Start **Blender-first** (`Blender 5.2.3 LTS` at `J:\Blender\blender.exe`), with **Godot 4.7.2** added later via a pluggable `RenderBackend` interface. | Fits the GTX 1660 Ti (6 GB VRAM) cleanly, avoids Unreal 5 VRAM/shader overhead, and avoids maintaining two 3D formats on Day 1. |
| **D03** | Subscription-backed LLM control via local **Antigravity CLI (`agy`)**—no paid API keys. | Powered directly by Google AI Pro monthly plan. |
| **D04** | Split repos cleanly: `CGIStudio/` (app), `cgi-studio-kit/` (shared Blender/Godot plugins + filmmaking skills), `~/CGIProjects/` (local heavy media). | Plugins stay versioned, cross-project, and directly usable manually in Blender; heavy renders stay out of Git. |
| **D05** | 3-tier proxy pipeline (`blocking` 540p EEVEE, `lookdev` 720p, `final` 1080p/4K Cycles CUDA + OIDN) with non-blocking async annotation queue. | Keeps directing fast and responsive on 6 GB VRAM. |
| **D06** | Vertical Slice 1 target film: **5 interior shots** of an **anthropomorphic cowboy crow entering an old Western saloon** (pure animation first; music-sync in Slice 2 / M6). | Single set + single rigged hero character exercises modeling, rigging, cinematography, lighting, grading, annotations, and homebrew plugins cleanly. |
| **D07** | NLE timeline must have dedicated separate rows for **Scenes**, **Shots**, **Video**, **Annotations**, and **Audio**. | Matches directorial structure and keeps scene/shot tagging first-class. |
| **D08** | Annotations must be **queueable** while the agent edits or Blender renders, supporting paused frame drawing + voice/text + plugin selection + plugin authoring. | Eliminates dead wait time during rendering on limited GPU hardware. |

---

## Reversible Baselines (`B01`..`B08` — Pragmatic Defaults, Easy to Revise)

| ID | Baseline | Notes / When to Revisit |
| :--- | :--- | :--- |
| **B01** | Frontend: React 19 + TypeScript + Vite + Tailwind + Three.js (`@react-three/fiber`) served locally at `127.0.0.1:5173`. | Can wrap in Tauri v2 later if native OS file pickers/packaging are wanted. |
| **B02** | Backend: Python FastAPI + SQLite (`studio.db`) at `127.0.0.1:8420`. | Keeps backend, Blender scripting, and audio analysis in one Python ecosystem. |
| **B03** | Per-target FIFO job queue + max 1 concurrent GPU render slot. | Prevents VRAM OOM on 6 GB GTX 1660 Ti while allowing `agy` edits on Shot B during Blender render of Shot A. |
| **B04** | Render PNG image sequences first, then encode short-GOP (`-g 6`) H.264 proxies via `ffmpeg`. | Guarantees resumable long renders and exact frame-by-frame browser `<video>` scrubbing. |
| **B05** | Local voice transcription (M6) via standalone `whisper.cpp` (`whisper-cli.exe`). | Avoids Python 3.14 binary-wheel friction with PyTorch/faster-whisper while remaining 100% offline. |
| **B06** | Audio beat/onset analysis (M6) via `librosa` (in a dedicated Python 3.12 venv if 3.14 wheels lag) or `scipy` DSP fallback. | Outputs plain `audio_analysis.json` consumed by Blender/Godot shot scripts. |
| **B07** | Normalized `[0..1]` annotation stroke coordinates composited server-side via Pillow onto `clean_frame.png`. | Keeps drawn annotations resolution-independent across 540p/720p/1080p/4K. |
| **B08** | Default 24 fps cinematic frame rate across all tiers. | Configurable per project in `project.json`. |
