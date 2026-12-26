# 01 — Phase 0 Data Contracts (Blocking Interfaces)

> **Phase 0 Rule:** Define and validate all Pydantic (backend) and TypeScript (frontend) schemas matching these contracts before implementing UI features or engine workers.

---

## 1. Local Project Folder Layout (`~/CGIProjects/<project_slug>/`)
```text
<project_slug>/
├── project.json                   # Authoritative sequence, scenes, shots, assets, audio tracks
├── assets/
│   ├── <asset_id>/
│   │   ├── asset.json             # Asset metadata, version, generator script path
│   │   ├── build_<asset_id>.py    # Deterministic Blender Python generator script
│   │   ├── <asset_id>.blend       # Saved Blender source asset
│   │   └── <asset_id>.glb         # Auto-exported GLB for Three.js 3D Model View
├── shots/
│   └── <shot_id>/
│       ├── shot.json              # Shot spec (camera, lens, lighting, blocking, plugin calls)
│       ├── render_<shot_id>.py    # Deterministic Blender shot assembly & animation script
│       ├── frames/<tier>/         # Resumable PNG sequences (frame_0001.png...)
│       ├── proxy_blocking.mp4     # 540p short-GOP (-g 6) H.264 NLE proxy
│       ├── proxy_lookdev.mp4      # 720p short-GOP (-g 6) H.264 NLE proxy
│       └── final.mp4              # 1080p/4K master clip
├── audio/
│   ├── <track_id>.wav
│   └── <track_id>.analysis.json   # Slice 2: waveform peaks + BPM/beats/onsets/energy
├── annotations/
│   └── <annotation_id>/
│       ├── packet.json            # Structured annotation payload sent to agy CLI
│       ├── clean_frame.png        # Exact frame extracted via ffmpeg
│       ├── annotated_frame.png    # Clean frame + user's drawn canvas strokes composited
│       └── voice.webm             # Optional raw voice note recording (Slice 2)
├── exports/
│   └── <project_slug>_<tier>_<timestamp>.mp4
└── studio.db                      # Per-project SQLite database for job queue & history
```

---

## 2. `project.json` Schema
```json
{
  "schema_version": 1,
  "project_id": "crow-in-the-saloon",
  "title": "Crow in the Saloon",
  "fps": 24,
  "default_backend": "blender",
  "active_preview_tier": "blocking",
  "assets": [
    {
      "id": "saloon_interior",
      "name": "Old Western Saloon (Interior)",
      "kind": "set",
      "script_path": "assets/saloon_interior/build_saloon_interior.py",
      "blend_path": "assets/saloon_interior/saloon_interior.blend",
      "glb_path": "assets/saloon_interior/saloon_interior.glb",
      "content_hash": "sha256:..."
    },
    {
      "id": "cowboy_crow",
      "name": "Cowboy Crow",
      "kind": "character",
      "script_path": "assets/cowboy_crow/build_cowboy_crow.py",
      "blend_path": "assets/cowboy_crow/cowboy_crow.blend",
      "glb_path": "assets/cowboy_crow/cowboy_crow.glb",
      "rigged": true,
      "content_hash": "sha256:..."
    }
  ],
  "scenes": [
    {
      "id": "scene_01",
      "name": "Saloon Entrance",
      "order": 1,
      "color": "#d97706",
      "shot_ids": ["shot_01", "shot_02", "shot_03", "shot_04", "shot_05"]
    }
  ],
  "shots": [
    {
      "id": "shot_01",
      "scene_id": "scene_01",
      "name": "01 — Batwing Doors Silhouette",
      "order": 1,
      "duration_frames": 96,
      "backend": "blender",
      "script_path": "shots/shot_01/render_shot_01.py",
      "spec_path": "shots/shot_01/shot.json",
      "status": "ready",
      "dirty": false,
      "active_proxy_tier": "blocking",
      "proxy_paths": {
        "blocking": "shots/shot_01/proxy_blocking.mp4"
      },
      "content_hash": "sha256:..."
    }
  ],
  "audio_tracks": []
}
```

---

## 3. `shot.json` Schema (Declarative Director Spec)
```json
{
  "schema_version": 1,
  "shot_id": "shot_01",
  "scene_id": "scene_01",
  "description": "Wide establishing shot from inside the dark saloon looking toward batwing doors as Cowboy Crow silhouette pushes them open.",
  "duration_frames": 96,
  "fps": 24,
  "asset_refs": ["saloon_interior", "cowboy_crow"],
  "camera": {
    "focal_length_mm": 28.0,
    "fstop": 4.0,
    "use_dof": true,
    "movement": "slow_dolly_in",
    "dutch_roll_deg": 0.0
  },
  "lighting": {
    "preset": "western_saloon",
    "intensity_scale": 1.0,
    "rim_boost": 1.4
  },
  "grading": {
    "view_transform": "AgX",
    "look": "AgX - Medium High Contrast",
    "exposure": 0.0
  },
  "plugin_invocations": [
    {
      "plugin_id": "cgi_studio_cinematography",
      "operation_id": "apply_lighting_rig",
      "params": { "preset": "western_saloon", "rim_boost": 1.4 }
    }
  ]
}
```

---

## 4. Annotation Packet (`annotations/<id>/packet.json`)
```json
{
  "schema_version": 1,
  "annotation_id": "ann_20261226_081500_01",
  "project_id": "crow-in-the-saloon",
  "target_kind": "shot",
  "scene_id": "scene_01",
  "shot_id": "shot_03",
  "asset_id": null,
  "frame_in_shot": 42,
  "timecode_in_shot_sec": 1.75,
  "global_timecode_sec": 9.75,
  "instruction_text": "Tilt the hat brim up slower and push a stronger warm lantern rim light along the left side of his beak.",
  "voice_transcript": null,
  "drawn_strokes_json": [
    { "tool": "arrow", "color": "#ef4444", "width": 4, "points": [[0.42, 0.31], [0.51, 0.28]] }
  ],
  "clean_frame_path": "annotations/ann_20261226_081500_01/clean_frame.png",
  "annotated_frame_path": "annotations/ann_20261226_081500_01/annotated_frame.png",
  "selected_plugins": [
    { "plugin_id": "cgi_studio_cinematography", "operation_id": "apply_lighting_rig" }
  ],
  "author_plugin_request": false,
  "audio_beat_context": null,
  "requested_render_tier": "blocking",
  "created_at_utc": "2026-12-26T14:15:00Z"
}
```
*Note:* Stroke coordinates are normalized `[0.0, 1.0]` relative to frame dimensions so overlays scale cleanly across `540p`, `720p`, `1080p`, and `4K`.

---

## 5. SQLite Job Queue (`studio.db`)
Single `jobs` table driving all asynchronous work:
- `id` (`TEXT PRIMARY KEY`)
- `kind` (`TEXT`: `agent_annotate` | `agent_chat` | `agent_author_plugin` | `build_asset` | `render_shot` | `export_mp4` | `analyze_audio` | `transcribe_voice`)
- `target_key` (`TEXT`: e.g., `shot:shot_03`, `asset:cowboy_crow`, `plugin:dust_motes`, `project:export`) — **enforces strict FIFO per `target_key` so two jobs never mutate the same shot/asset concurrently!**
- `status` (`TEXT`: `queued` | `running` | `succeeded` | `failed` | `canceled`)
- `priority` (`INTEGER`, lower runs first; user preview renders > background lookdev/master)
- `payload_json` (`TEXT`)
- `result_json` (`TEXT`)
- `log_path` (`TEXT`)
- `progress` (`REAL` `0.0..1.0`, updated live from Blender `Fra:12` stdout lines!)
- `created_at`, `started_at`, `finished_at` (`TEXT` ISO-8601 UTC)

---

## 6. Audio Analysis Contract (`audio/<track_id>.analysis.json`, Slice 2)
```json
{
  "schema_version": 1,
  "track_id": "theme_01",
  "duration_sec": 32.4,
  "sample_rate": 44100,
  "bpm": 92.0,
  "beats_sec": [0.652, 1.304, 1.956],
  "downbeats_sec": [0.652, 3.261],
  "onsets_sec": [0.652, 0.980, 1.304],
  "waveform_peaks": [0.02, 0.14, 0.68],
  "energy_curve_24fps": {
    "rms": [0.05, 0.12],
    "bass": [0.02, 0.45],
    "mid": [0.04, 0.22],
    "high": [0.01, 0.18]
  }
}
```
