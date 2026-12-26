# 03 — NLE, 3D Model View & Annotation UI Specification

## 1. Workspace Layout (3 Primary Modes + Persistent Right Dock)

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ Top Bar: [Project: Crow in the Saloon]  [Model View | NLE View]         │
│          [Tier: Blocking 540p ▾]  [Export MP4]  [Queue: 1 Running, 2 Q] │
├───────────────────────────────────────────────────┬─────────────────────┤
│                                                   │ Right Dock (Tabs)   │
│   MAIN STAGE                                      │ • Director Chat     │
│   • In Model View: Three.js 3D Viewport           │ • Queue & Logs      │
│   • In NLE View: Video Player + Draw Overlay      │ • Plugins (Kit)     │
│                                                   │                     │
├───────────────────────────────────────────────────┴─────────────────────┤
│ BOTTOM PANE                                                             │
│ • In Model View: Asset Selector (Saloon, Cowboy Crow) + Inspector       │
│ • In NLE View: Multi-Row Timeline                                       │
│     [SCENES ] | ██████ Scene 01: Saloon Entrance ████████████████████ | │
│     [SHOTS  ] | [01 Doors][02 Boots][03 Hat Tilt][04 Walk][05 Bar]    | │
│     [VIDEO  ] | [▓▓ proxy][▓▓ proxy][▓▓ rendering 45%][▓▓][▓▓]        | │
│     [NOTES  ] |      ●          ◆(queued)               ●             | │
│     [AUDIO  ] | ▁▂▆█▄▂▁▃▇█▅▃▁▂▅█▆▄▂▁ (Slice 2: waveform + beat ticks) | │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. 3D Model Inspection View (`Model View`)
- Powered by **Three.js + `@react-three/fiber` + `@react-three/drei`** loading each asset's `.glb` directly from the local backend.
- **Controls:**
  - Orbit / Pan / Zoom + Reset Camera + Front/Side/3/4 camera presets.
  - **Display toggles:** Shaded, Wireframe overlay, Skeleton / Armature Bones helper (crucial for inspecting the Cowboy Crow rig!), Grid floor, Turntable auto-spin, Studio vs. Warm Saloon HDRI preview light.
  - **Model Stats badge:** Triangle count, mesh list, bone count, material count.
  - **Model Annotation / Revise button:** Pause/freeze the 3D viewport snapshot, draw lines directly on the 3D view, and queue an `agent_annotate` job targeting `asset:cowboy_crow` or `asset:saloon_interior`!

---

## 3. NLE View & Multi-Row Timeline (`NLE View`)
- **Explicit Separate Rows (Required):**
  1. **Scenes Row:** Colored span bars grouping shots by `scene_id` (click to select/filter scene, double-click to rename, button to add scene).
  2. **Shots Row:** Individual labeled shot clips with exact duration (`frames` / `seconds`), render-tier badge (`540p`/`720p`/`1080p`), and live status pill (`Ready`, `Dirty`, `Agent Editing`, `Rendering 45%`, `Error`). Supports reordering shots, adjusting duration, adding a shot, and one-click **Re-Render Shot (Blocking / Lookdev / Final)**.
  3. **Video Row:** Visual strip with start/mid/end thumbnails and visual indicator when a shot proxy is stale or rendering.
  4. **Annotations Row:** Clickable pins positioned at exact frame timestamps (`● Done`, `◆ Queued`, `◉ Running`, `✕ Failed`). Clicking a pin jumps the playhead to that frame and displays the saved drawn overlay + note!
  5. **Audio Row:** Clear canvas-rendered peak waveform (placeholder track in Slice 1; full waveform + vertical beat/downbeat markers in Slice 2).
- **Transport Controls:** Play/Pause (`Space`), Step Frame (`←`/`→` ±1 frame at 24fps), Jump Prev/Next Shot (`↑`/`↓`), Timecode display (`MM:SS:FF` + `Shot 03 · Fr 42/72`), Zoom timeline slider.
- **60 FPS Performance Rule (from `Terpsichore` audit):** Keep live playhead scrubbing in a mutable ref + `requestAnimationFrame` canvas draw loop; never dispatch 60Hz time updates into Zustand/React state.

---

## 4. Pause, Draw, Dictate & Plugin-Tag Overlay
- Whenever playback is paused (or user clicks **Annotate Frame**), a transparent HTML5 Canvas sits directly over the `<video>` frame:
  - **Drawing Tools:** Freehand pen, Arrow, Rectangle/Framing Box, Circle, Color picker (`Red`, `Yellow`, `Cyan`, `White`), Undo stroke, Clear.
  - **Input:** Text instruction box + **Hold/Click to Record Voice Note** button (`MediaRecorder` → Slice 2 local `whisper.cpp` transcription; graceful text fallback if mic unavailable).
  - **Plugin Picker (Auto-populated from `cgi-studio-kit`):** Searchable multi-select chips grouped by category (`camera`, `lighting`, `grading`, `physics`, `rigging`, `animation`). Selecting a plugin injects its `plugin_id` + `operation_id` into `packet.json` so the agent uses it explicitly.
  - **"Also Author/Revise Plugin" Checkbox:** Marks `author_plugin_request: true`, telling the agent to create or update a reusable plugin in `cgi-studio-kit` before applying it to the shot.
  - **Queue Note Button:** Immediately submits to queue, clears overlay, and returns control to the user with zero waiting!

---

## 5. Director Chat & Homebrew Plugin Drawer (Right Dock)
- **Director Chat Tab:** Conversational interface for broader direction (*"Make all 5 shots slightly moodier"*, *"Generate a new `western_dust_motes` Blender plugin for floating sunlit dust particles and add it to Shots 1 & 2"*). Every chat turn queues cleanly as an `agent_chat` or `agent_author_plugin` job through `agy` CLI.
- **Queue & Logs Tab:** Live list of Running / Queued / Completed / Failed jobs with progress bar, cancel button, and expandable raw stdout/stderr log viewer.
- **Plugins Tab:** Live catalog of all plugins discovered in `cgi-studio-kit` (showing engine, categories, operations, and quick **"Revise Plugin"** shortcut).
