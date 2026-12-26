# 00 — Project Overview & Goals

## 1. Vision
**CGIStudio** is a local desktop/web filmmaking workstation that lets a director build, inspect, critique, and render deterministic 3D animated films by directing an LLM agent (**Antigravity CLI `agy` on Google AI Pro**) in **filmmaking vernacular** (lenses, blocking, camera rigs, motivated lighting, color grading, editing) rather than using diffusion/ML video generators.

## 2. Core Capabilities
1. **3D Model Inspection View:** Inspect generated/imported `.glb` characters, sets, props, materials, wireframe, turntable, and armature skeletons in real time via Three.js.
2. **Multi-Track NLE View:** Play, pause, and frame-step generated shot proxies with dedicated timeline rows for **Scenes**, **Shots**, **Video**, **Annotations**, and **Audio (waveforms)**.
3. **Queueable Multimodal Frame Annotations:** Pause anywhere, draw lines/arrows/callouts directly onto the frame, dictate a voice note (or type text), tag specific plugins (lighting, camera, physics, rigging, grading), and enqueue the revision while continuing to scrub and annotate other shots.
4. **Homebrew Plugin Authoring:** Ask the agent from chat or an annotation to author or revise reusable plugins inside the sibling **`cgi-studio-kit`** repository—instantly discoverable in CGIStudio's annotation UI and usable manually in Blender (and later Godot).
5. **Audio-Reactive Sync (Slice 2):** Crisp waveform rendering + offline BPM/beat/onset/energy JSON analysis so the agent can sync cuts, lighting pulses, and character animations directly to music beats.
6. **MP4 Assembly & Mastering:** Stitch shot sequences + color grade + audio tracks into final `1080p`/`4K` MP4s via `ffmpeg`.

## 3. Hardware & Operational Constraints
- **GPU:** NVIDIA GeForce GTX 1660 Ti (**6 GB VRAM**, Turing, CUDA supported, no hardware RT cores).
- **Consequence:** Live previews MUST run as fast, low-res proxies (`540p` EEVEE blocking / `720p` lookdev) while heavy `1080p`/`4K` Cycles renders run asynchronously in the background queue.
- **LLM Control:** Driven exclusively via local **`agy` CLI** (Google AI Pro subscription), zero external API keys.
- **Data Boundaries:**
  - `CGIStudio/` (Git): Application frontend, backend daemon, runner scripts, tests, docs.
  - `cgi-studio-kit/` (Git): Reusable Blender 5.2+ addons, future Godot 4.7+ cinematic plugins, filmmaking reference docs, Antigravity skills.
  - `~/CGIProjects/<ProjectName>/` (Local disk only): Heavy `.blend` files, `.glb` exports, PNG frame sequences, proxy MP4s, audio stems, final renders.

## 4. Vertical Slice 1 ("Crow in the Saloon")
Before tackling music-sync or Godot, Vertical Slice 1 proves the entire end-to-end filmmaking loop on a single cohesive short:
- **Subject:** An anthropomorphic crow in cowboy garb entering an old Western saloon.
- **Scope:** **1 interior saloon set + 1 articulated cowboy crow character + 5 cinematic shots** (pure animation first; music-sync follows immediately in Slice 2).
- **Success bar:** User inspects the saloon & cowboy crow in 3D Model View, watches all 5 shots assembled in the NLE, queues at least 2 drawn+text/voice annotations (invoking `cgi_studio_cinematography` and a homebrewed plugin) while rendering runs asynchronously, watches the updated shots automatically refresh in the NLE, and exports the assembled 5-shot short to MP4.
