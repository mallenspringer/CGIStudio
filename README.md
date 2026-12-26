# CGIStudio

Local, LLM-directed **3D CGI filmmaking studio** powered by **Antigravity CLI (`agy`)**, **Blender 5.2 LTS** (with pluggable **Godot 4.7 Movie Maker** support planned), and **`ffmpeg`**.

Direct deterministic 3D animation, cameras, lighting, rigs, and color grading using **filmmaking vernacular**, frame-accurate drawn annotations, and voice notes—without diffusion/ML image generation and without API billing (runs on your Google AI Pro subscription via `agy` CLI).

---

## Prerequisites & One-Time Setup

1. **Blender 5.2.3 LTS:** Already installed at `J:\Blender\blender.exe` (configured in `config/studio.defaults.json`).
2. **`ffmpeg` / `ffprobe`:** Already on `PATH` (`8.1.1`).
3. **Install & Authenticate Antigravity CLI (`agy`):**
   In Windows PowerShell 5.1 (download to file first because `install.ps1` is served as `application/octet-stream`):
   ```powershell
   Invoke-WebRequest -UseBasicParsing -Uri "https://antigravity.google/cli/install.ps1" -OutFile "$env:TEMP\agy-install.ps1"
   powershell -ExecutionPolicy Bypass -File "$env:TEMP\agy-install.ps1"
   ```
   Open a fresh PowerShell window and run `agy login` (or `agy`) once to complete the **Continue with Google** browser sign-in so headless `agy -p` jobs use your Google AI Pro subscription.
4. **Shared Plugin & Filmmaking Kit:** Sibling repo at `C:\Users\Michael\Documents\00 - apps\cgi-studio-kit` (registered as a global Antigravity plugin and linkable in Blender via **Preferences → File Paths → Script Directories**).

---

## Documentation Authority Order

Read `dev_docs/` in order—higher-numbered implementation details never override lower-numbered contracts:
1. `dev_docs/00_PROJECT_OVERVIEW.md`
2. `dev_docs/01_DATA_CONTRACTS.md` *(Phase 0 blocking contracts)*
3. `dev_docs/02_ARCHITECTURE_AND_PIPELINE.md`
4. `dev_docs/03_NLE_MODELVIEW_AND_ANNOTATION_UI.md`
5. `dev_docs/04_RENDER_AND_AUDIO_PIPELINE.md`
6. `dev_docs/05_IMPLEMENTATION_PLAN.md`
7. `dev_docs/06_VERTICAL_SLICE_CROW_SALOON.md`
8. `dev_docs/07_DECISIONS.md`
