# CGIStudio — Agent & Orchestrator Operating Contract

## 1. Authority Hierarchy
When specs conflict, lower numbers win:
`00_PROJECT_OVERVIEW` > `01_DATA_CONTRACTS` > `02_ARCHITECTURE_AND_PIPELINE` > `03_NLE_MODELVIEW_AND_ANNOTATION_UI` > `04_RENDER_AND_AUDIO_PIPELINE` > `05_IMPLEMENTATION_PLAN` > `06_VERTICAL_SLICE_CROW_SALOON` > `07_DECISIONS`.

## 2. Hard Invariants
- **No ML/diffusion image generation.** All imagery and video are produced deterministically by 3D engines (Blender 5.2 LTS first; Godot 4.7 adapter in Phase 4).
- **Subscription CLI only (no API keys).** Agent automation invokes the local `agy` CLI (`agy -p ... --output-format json`) — never require `GEMINI_API_KEY` or paid API calls.
- **Hardware constraint (GTX 1660 Ti, 6 GB VRAM):** Interactive iteration MUST use `blocking` (`540p` EEVEE) or `lookdev` (`720p`) proxy tiers; never trigger blocking 4K Cycles renders on the UI thread.
- **Local media vs. shared plugins:** Generated film projects, `.blend` files, proxy videos, and MP4 exports live strictly in the local projects root (`~/CGIProjects/`). Reusable Blender/Godot plugins live in `C:\Users\Michael\Documents\00 - apps\cgi-studio-kit` with valid `manifest.json` and `AGENT_API.md`.
- **Blender executable path:** Read from `config/studio.defaults.json` (`J:\Blender\blender.exe`) with optional override in `config/studio.local.json`. Always invoke Blender with `--background --python-exit-code 1`.
- **Short-GOP proxy videos:** Encode NLE proxy `.mp4` clips with `-g 6 -keyint_min 6 -sc_threshold 0 -pix_fmt yuv420p -movflags +faststart` so browser `<video>` frame stepping is exact.
- **Never edit tests to hide defects.** Every milestone has an explicit verification command in `dev_docs/05_IMPLEMENTATION_PLAN.md` that must pass green before moving on.

## 3. Sibling Studio Kit
Consult `C:\Users\Michael\Documents\00 - apps\cgi-studio-kit\CATALOG.md` and `reference/cinematography/filmmaking-vernacular.md` before writing cinematography, lighting, or Blender headless code.
