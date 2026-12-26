"""CGIStudio FastAPI local daemon (M0 + M1)."""

from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import RenderTierConfig, StudioConfig, default_repo_root, load_studio_config
from .contracts import (
    AnnotationPacket,
    AudioAnalysis,
    AudioTrackRef,
    DrawnStroke,
    JobKind,
    JobRecord,
    JobStatus,
    PluginManifest,
    ProjectSpec,
    RenderBackendName,
    SceneSpec,
    SelectedPluginRef,
    ShotSpec,
    ShotSummary,
)
from .services.annotation_service import (
    build_director_annotation_prompt,
    save_asset_snapshot_annotation,
    save_shot_annotation,
)
from .services.audio_service import (
    build_audio_beat_context,
    generate_demo_western_beat_wav,
    import_audio_bytes,
    sanitize_track_id,
)
from .services.crow_saloon_seeder import seed_crow_in_the_saloon
from .services.job_runner import EventHub, JobHandler, JobManager
from .services.plugin_discovery import PluginDiscoveryResult, PluginDiscoveryService
from .services.plugin_validator import PluginSmokeTestResult, smoke_test_blender_plugin
from .services.project_store import ProjectStore
from .services.voice_service import get_voice_status, transcribe_audio_file


_MIME_MAP = {
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".mp4": "video/mp4",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".json": "application/json",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "video/webm",
}


class RenderShotRequest(BaseModel):
    tier: str = "blocking"
    max_frames: int | None = None
    force_rerender: bool = False
    resume: bool = True


class ApplyGradingPresetRequest(BaseModel):
    preset_id: str


class UpdateShotBackendRequest(BaseModel):
    backend: RenderBackendName


GRADING_PRESETS: list[dict[str, Any]] = [
    {
        "id": "western_master",
        "label": "Western Master",
        "description": "AgX Medium High Contrast + warm/cool split + subtle lantern Fog Glow bloom.",
        "look": "AgX - Medium High Contrast",
        "exposure": 0.05,
        "compositor_preset": "western_master",
    },
    {
        "id": "western_warm_cool",
        "label": "Western Warm/Cool",
        "description": "Cool doorway shadows balanced against warm amber saloon lantern highlights.",
        "look": "AgX - Medium High Contrast",
        "exposure": 0.0,
        "compositor_preset": "western_warm_cool",
    },
    {
        "id": "lantern_bloom",
        "label": "Lantern Bloom",
        "description": "Punchy AgX contrast with soft amber Fog Glow halation around practical lanterns.",
        "look": "AgX - Punchy",
        "exposure": 0.1,
        "compositor_preset": "lantern_bloom",
    },
    {
        "id": "noir_contrast",
        "label": "Noir High Contrast",
        "description": "Deep cool-slate shadows and crisp highlights for moody silhouette shots.",
        "look": "AgX - High Contrast",
        "exposure": -0.15,
        "compositor_preset": "noir_contrast",
    },
    {
        "id": "clean_neutral",
        "label": "Clean Neutral (No Comp)",
        "description": "AgX Base Contrast with compositor disabled for raw blocking checks.",
        "look": "AgX - Base Contrast",
        "exposure": 0.0,
        "compositor_preset": "none",
    },
]


class ExportProjectRequest(BaseModel):
    tier: str = "blocking"


class AssetSnapshotAnnotationRequest(BaseModel):
    asset_id: str
    instruction_text: str = ""
    snapshot_data_url: str
    drawn_strokes_json: list[DrawnStroke] = Field(default_factory=list)
    selected_plugins: list[SelectedPluginRef] = Field(default_factory=list)
    author_plugin_request: bool = False


class ShotAnnotationRequest(BaseModel):
    scene_id: str | None = None
    shot_id: str
    frame_in_shot: int = Field(default=0, ge=0)
    timecode_in_shot_sec: float = Field(default=0.0, ge=0.0)
    global_timecode_sec: float = Field(default=0.0, ge=0.0)
    instruction_text: str = ""
    drawn_strokes_json: list[DrawnStroke] = Field(default_factory=list)
    selected_plugins: list[SelectedPluginRef] = Field(default_factory=list)
    author_plugin_request: bool = False
    requested_render_tier: str = "blocking"
    snapshot_data_url: str | None = None
    auto_render: bool = True
    max_frames: int | None = None
    voice_transcript: str | None = None
    voice_rel_path: str | None = None


class UpdateAudioTrackRequest(BaseModel):
    name: str | None = None
    offset_sec: float | None = None
    volume: float | None = Field(default=None, ge=0.0, le=2.0)
    muted: bool | None = None


class DirectorChatRequest(BaseModel):
    message: str
    selected_plugins: list[SelectedPluginRef] = Field(default_factory=list)
    author_plugin_request: bool = False


class AuthorPluginRequest(BaseModel):
    description: str
    plugin_name_hint: str | None = None
    target_plugin_id: str | None = None
    apply_to_shot_id: str | None = None


class CreateProjectRequest(BaseModel):
    project_id: str
    title: str
    fps: int = Field(default=24, gt=0)
    default_backend: RenderBackendName = "blender"


class UpsertShotRequest(BaseModel):
    shot: ShotSummary
    shot_spec: ShotSpec | None = None


class EnqueueJobRequest(BaseModel):
    kind: JobKind
    target_key: str
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: int = 100


def _check_executable(exe: str) -> dict[str, Any]:
    p = Path(exe)
    if p.is_absolute():
        return {"path": exe, "available": p.exists()}
    resolved = shutil.which(exe)
    return {"path": resolved or exe, "available": resolved is not None}


def create_app(
    config: StudioConfig | None = None,
    *,
    projects_root: Path | None = None,
    kit_root: Path | None = None,
    custom_handlers: dict[str, JobHandler] | None = None,
    mock_agy: bool = False,
) -> FastAPI:
    cfg = config or load_studio_config()
    resolved_projects_root = Path(projects_root) if projects_root is not None else Path(cfg.paths.projects_root)
    resolved_kit_root = Path(kit_root) if kit_root is not None else Path(cfg.paths.cgi_studio_kit_root)

    plugin_service = PluginDiscoveryService(resolved_kit_root)
    project_store = ProjectStore(resolved_projects_root)
    event_hub = EventHub()
    job_manager = JobManager(
        config=cfg,
        project_store=project_store,
        event_hub=event_hub,
        custom_handlers=custom_handlers,
        mock_agy=mock_agy,
        kit_root=resolved_kit_root,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            job_manager.shutdown_all()

    app = FastAPI(title="CGIStudio Daemon", version="0.1.0", lifespan=lifespan)
    app.state.config = cfg
    app.state.plugin_service = plugin_service
    app.state.project_store = project_store
    app.state.event_hub = event_hub
    app.state.job_manager = job_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            f"http://127.0.0.1:{cfg.server.frontend_port}",
            f"http://localhost:{cfg.server.frontend_port}",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- Health & Config ---

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        voice_info = get_voice_status(
            cfg.paths.whisper_cli_exe,
            cfg.paths.whisper_model_path,
            default_repo_root(),
        )
        return {
            "status": "ok",
            "app": "CGIStudio",
            "milestone": "M0",
            "capabilities": ["projects", "plugins", "job_queue", "websocket", "audio", "voice", "godot"],
            "tools": {
                "blender": _check_executable(cfg.paths.blender_exe),
                "godot": _check_executable(cfg.paths.godot_console_exe),
                "ffmpeg": _check_executable(cfg.paths.ffmpeg_exe),
                "ffprobe": _check_executable(cfg.paths.ffprobe_exe),
                "agy": _check_executable(cfg.paths.agy_cli_exe),
                "whisper_cli": {
                    "path": voice_info["whisper_cli_path"],
                    "available": voice_info["whisper_cli_available"],
                },
                "whisper_model": {
                    "path": voice_info["whisper_model_path"],
                    "available": voice_info["whisper_model_available"],
                },
                "cgi_studio_kit": {"path": str(resolved_kit_root), "available": resolved_kit_root.exists()},
            },
        }

    @app.get("/api/voice/status")
    def voice_status() -> dict[str, Any]:
        return get_voice_status(
            cfg.paths.whisper_cli_exe,
            cfg.paths.whisper_model_path,
            default_repo_root(),
        )

    @app.get("/api/config/tiers")
    def get_tiers() -> dict[str, RenderTierConfig]:
        return cfg.render_tiers

    @app.get("/api/grading/presets")
    def get_grading_presets() -> list[dict[str, Any]]:
        return GRADING_PRESETS

    # --- Plugin Discovery ---

    @app.get("/api/plugins", response_model=PluginDiscoveryResult)
    def list_plugins() -> PluginDiscoveryResult:
        return plugin_service.discover()

    @app.get("/api/plugins/{plugin_id}", response_model=PluginManifest)
    def get_plugin(plugin_id: str) -> PluginManifest:
        plugin = plugin_service.get_plugin(plugin_id)
        if plugin is None:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found.")
        return plugin

    @app.post("/api/plugins/refresh", response_model=PluginDiscoveryResult)
    def refresh_plugins() -> PluginDiscoveryResult:
        result = plugin_service.discover()
        for pid in job_manager.active_project_ids():
            event_hub.publish(
                pid,
                {
                    "type": "plugins_refreshed",
                    "project_id": pid,
                    "plugins": [p.model_dump() for p in result.plugins],
                    "errors": result.errors,
                    "smoke_results": [],
                },
            )
        return result

    @app.post("/api/plugins/{plugin_id}/smoke-test", response_model=PluginSmokeTestResult)
    def smoke_test_plugin(plugin_id: str) -> PluginSmokeTestResult:
        plugin_dir = resolved_kit_root / "blender_addons" / plugin_id
        if not plugin_dir.exists():
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found.")
        return smoke_test_blender_plugin(plugin_id, resolved_kit_root, cfg.paths.blender_exe)

    @app.post("/api/projects/{project_id}/plugins/author", response_model=JobRecord, status_code=202)
    def author_plugin_endpoint(project_id: str, req: AuthorPluginRequest) -> JobRecord:
        try:
            pdir = project_store.project_dir(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not (pdir / "project.json").exists():
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
        if not req.description.strip():
            raise HTTPException(status_code=400, detail="Plugin description cannot be empty.")

        target_id = req.target_plugin_id or req.plugin_name_hint or "new"
        schema_path = resolved_kit_root / "schemas" / "plugin-manifest.schema.json"
        catalog_path = resolved_kit_root / "CATALOG.md"
        shot_note = f"\nAfter smoke-testing, wire the plugin into shot '{req.apply_to_shot_id}'." if req.apply_to_shot_id else ""
        prompt = (
            "Follow the `cgi-author-plugin` skill.\n\n"
            f"Target kit folder: {resolved_kit_root / 'blender_addons'}\n"
            f"Manifest schema: {schema_path}\n"
            f"Catalog: {catalog_path}\n"
            f"Plugin ID hint: {req.target_plugin_id or req.plugin_name_hint or '(choose snake_case id)'}\n\n"
            f"Specification:\n{req.description.strip()}{shot_note}"
        )
        runner = job_manager.get_runner(project_id)
        return runner.enqueue(
            kind="agent_author_plugin",
            target_key=f"plugin:{target_id}",
            payload={
                "prompt": prompt,
                "author_plugin_request": True,
                "target_plugin_id": req.target_plugin_id,
                "apply_to_shot_id": req.apply_to_shot_id,
            },
            priority=45,
        )

    # --- Projects, Scenes & Shots ---

    @app.get("/api/projects", response_model=list[ProjectSpec])
    def list_projects() -> list[ProjectSpec]:
        return project_store.list_projects()

    @app.post("/api/projects", response_model=ProjectSpec, status_code=201)
    def create_project(req: CreateProjectRequest) -> ProjectSpec:
        try:
            return project_store.create_project(
                project_id=req.project_id,
                title=req.title,
                fps=req.fps,
                default_backend=req.default_backend,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}", response_model=ProjectSpec)
    def get_project(project_id: str) -> ProjectSpec:
        try:
            return project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/projects/{project_id}/scenes", response_model=ProjectSpec)
    def upsert_scene(project_id: str, scene: SceneSpec) -> ProjectSpec:
        try:
            return project_store.upsert_scene(project_id, scene)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/projects/{project_id}/shots", response_model=ProjectSpec)
    def upsert_shot(project_id: str, req: UpsertShotRequest) -> ProjectSpec:
        try:
            return project_store.upsert_shot(project_id, req.shot, req.shot_spec)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/shots/{shot_id}/spec", response_model=ShotSpec)
    def get_shot_spec(project_id: str, shot_id: str) -> ShotSpec:
        try:
            return project_store.get_shot_spec(project_id, shot_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Vertical Slice Seeding, Media Serving, Assets & 3D Snapshot Annotations (M2) ---

    @app.post("/api/projects/{project_id}/shots/{shot_id}/render", response_model=JobRecord, status_code=202)
    def render_shot_endpoint(
        project_id: str,
        shot_id: str,
        req: RenderShotRequest | None = None,
    ) -> JobRecord:
        body = req or RenderShotRequest()
        if body.tier not in cfg.render_tiers:
            raise HTTPException(status_code=400, detail=f"Unknown render tier '{body.tier}'.")
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not any(s.id == shot_id for s in project.shots):
            raise HTTPException(status_code=404, detail=f"Shot '{shot_id}' not found.")
        runner = job_manager.get_runner(project_id)
        return runner.enqueue(
            kind="render_shot",
            target_key=f"shot:{shot_id}",
            payload={
                "shot_id": shot_id,
                "tier": body.tier,
                "max_frames": body.max_frames,
                "force_rerender": body.force_rerender,
                "resume": body.resume,
            },
            priority=50,
        )

    @app.post("/api/projects/{project_id}/shots/{shot_id}/grading", response_model=ShotSpec)
    def apply_shot_grading_preset(
        project_id: str,
        shot_id: str,
        req: ApplyGradingPresetRequest,
    ) -> ShotSpec:
        preset = next((p for p in GRADING_PRESETS if p["id"] == req.preset_id), None)
        if preset is None:
            raise HTTPException(status_code=400, detail=f"Unknown grading preset '{req.preset_id}'.")
        try:
            project = project_store.get_project(project_id)
            shot_spec = project_store.get_shot_spec(project_id, shot_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        updated_spec = shot_spec.model_copy(
            update={
                "grading": shot_spec.grading.model_copy(
                    update={
                        "view_transform": "AgX",
                        "look": preset["look"],
                        "exposure": preset["exposure"],
                        "compositor_preset": preset["compositor_preset"],
                    }
                )
            }
        )
        project_store.save_shot_spec(project_id, updated_spec)
        updated_shot = None
        for idx, s in enumerate(project.shots):
            if s.id == shot_id:
                updated_shot = s.model_copy(update={"dirty": True, "status": "dirty"})
                project.shots[idx] = updated_shot
                break
        if updated_shot is not None:
            pdir = project_store.project_dir(project_id)
            _save_project_atomic(pdir, project)
            event_hub.publish(
                project_id,
                {"type": "shot_updated", "project_id": project_id, "shot": updated_shot.model_dump()},
            )
        return updated_spec

    @app.patch("/api/projects/{project_id}/shots/{shot_id}/backend", response_model=ShotSummary)
    def update_shot_backend(
        project_id: str,
        shot_id: str,
        req: UpdateShotBackendRequest,
    ) -> ShotSummary:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        updated_shot = None
        for idx, s in enumerate(project.shots):
            if s.id == shot_id:
                updated_shot = s.model_copy(
                    update={"backend": req.backend, "dirty": True, "status": "dirty"}
                )
                project.shots[idx] = updated_shot
                break
        if updated_shot is None:
            raise HTTPException(status_code=404, detail=f"Shot '{shot_id}' not found.")

        pdir = project_store.project_dir(project_id)
        _save_project_atomic(pdir, project)
        event_hub.publish(
            project_id,
            {"type": "shot_updated", "project_id": project_id, "shot": updated_shot.model_dump()},
        )
        return updated_shot

    @app.post("/api/projects/{project_id}/render-all", response_model=list[JobRecord], status_code=202)
    def render_all_shots_endpoint(
        project_id: str,
        req: RenderShotRequest | None = None,
    ) -> list[JobRecord]:
        body = req or RenderShotRequest()
        if body.tier not in cfg.render_tiers:
            raise HTTPException(status_code=400, detail=f"Unknown render tier '{body.tier}'.")
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        runner = job_manager.get_runner(project_id)
        queued: list[JobRecord] = []
        for idx, shot in enumerate(sorted(project.shots, key=lambda s: (s.order, s.id))):
            queued.append(
                runner.enqueue(
                    kind="render_shot",
                    target_key=f"shot:{shot.id}",
                    payload={
                        "shot_id": shot.id,
                        "tier": body.tier,
                        "max_frames": body.max_frames,
                        "force_rerender": body.force_rerender,
                        "resume": body.resume,
                    },
                    priority=50 + idx,
                )
            )
        return queued

    @app.post("/api/projects/{project_id}/export", response_model=JobRecord, status_code=202)
    def export_project_endpoint(
        project_id: str,
        req: ExportProjectRequest | None = None,
    ) -> JobRecord:
        body = req or ExportProjectRequest()
        if body.tier not in cfg.render_tiers:
            raise HTTPException(status_code=400, detail=f"Unknown render tier '{body.tier}'.")
        try:
            project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        runner = job_manager.get_runner(project_id)
        return runner.enqueue(
            kind="export_mp4",
            target_key="project:export",
            payload={"tier": body.tier},
            priority=40,
        )

    @app.get("/api/projects/{project_id}/exports")
    def list_project_exports(project_id: str) -> list[dict[str, Any]]:
        try:
            pdir = project_store.project_dir(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        exports_dir = pdir / "exports"
        if not exports_dir.exists():
            return []
        from datetime import datetime, timezone

        items: list[dict[str, Any]] = []
        for mp4 in sorted(exports_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
            stat = mp4.stat()
            items.append(
                {
                    "filename": mp4.name,
                    "rel_path": f"exports/{mp4.name}",
                    "size_bytes": stat.st_size,
                    "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                }
            )
        return items

    @app.get("/api/projects/{project_id}/annotations", response_model=list[AnnotationPacket])
    def list_project_annotations(project_id: str) -> list[AnnotationPacket]:
        try:
            pdir = project_store.project_dir(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        ann_dir = pdir / "annotations"
        if not ann_dir.exists():
            return []
        packets: list[AnnotationPacket] = []
        for pfile in sorted(ann_dir.glob("*/packet.json")):
            try:
                packets.append(AnnotationPacket.model_validate_json(pfile.read_text(encoding="utf-8")))
            except Exception:
                continue
        packets.sort(key=lambda a: a.created_at_utc)
        return packets

    @app.post("/api/projects/{project_id}/annotations", status_code=202)
    def create_shot_annotation(project_id: str, req: ShotAnnotationRequest) -> dict[str, Any]:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        shot = next((s for s in project.shots if s.id == req.shot_id), None)
        if shot is None:
            raise HTTPException(status_code=404, detail=f"Shot '{req.shot_id}' not found.")

        pdir = project_store.project_dir(project_id)
        ordered_shots = sorted(project.shots, key=lambda s: (s.order, s.id))
        shot_start_frames = 0
        for s in ordered_shots:
            if s.id == shot.id:
                break
            shot_start_frames += s.duration_frames
        shot_start_sec = shot_start_frames / float(max(1, project.fps))
        shot_duration_sec = shot.duration_frames / float(max(1, project.fps))
        audio_beat_context = build_audio_beat_context(
            project_dir=pdir,
            project=project,
            global_timecode_sec=req.global_timecode_sec,
            shot_start_sec=shot_start_sec,
            shot_duration_sec=shot_duration_sec,
            fps=project.fps,
        )

        voice_source_path: Path | None = None
        if req.voice_rel_path:
            try:
                candidate = project_store.resolve_project_file(project_id, req.voice_rel_path)
                if candidate.exists():
                    voice_source_path = candidate
            except ValueError:
                pass

        effective_instruction = req.instruction_text
        if not effective_instruction.strip() and req.voice_transcript and req.voice_transcript.strip():
            effective_instruction = req.voice_transcript.strip()

        try:
            packet = save_shot_annotation(
                project_dir=pdir,
                project_id=project_id,
                scene_id=req.scene_id or shot.scene_id,
                shot_id=req.shot_id,
                frame_in_shot=req.frame_in_shot,
                timecode_in_shot_sec=req.timecode_in_shot_sec,
                global_timecode_sec=req.global_timecode_sec,
                instruction_text=effective_instruction,
                strokes=req.drawn_strokes_json,
                selected_plugins=req.selected_plugins,
                author_plugin_request=req.author_plugin_request,
                requested_render_tier=req.requested_render_tier,
                fps=project.fps,
                ffmpeg_exe=cfg.paths.ffmpeg_exe,
                snapshot_data_url=req.snapshot_data_url,
                voice_transcript=req.voice_transcript,
                voice_source_path=voice_source_path,
                audio_beat_context=audio_beat_context,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        event_hub.publish(
            project_id,
            {"type": "annotation_created", "project_id": project_id, "annotation": packet.model_dump()},
        )
        prompt = build_director_annotation_prompt(
            packet=packet,
            project_dir=pdir,
            kit_root=resolved_kit_root,
            plugins=plugin_service.discover().plugins,
        )
        runner = job_manager.get_runner(project_id)
        job = runner.enqueue(
            kind="agent_annotate",
            target_key=f"shot:{req.shot_id}",
            payload={
                "annotation_id": packet.annotation_id,
                "shot_id": req.shot_id,
                "requested_render_tier": req.requested_render_tier,
                "auto_render": req.auto_render,
                "max_frames": req.max_frames,
                "prompt": prompt,
            },
            priority=40,
        )
        return {"annotation": packet.model_dump(), "job": job.model_dump()}

    # --- Audio Tracks & Local Voice Transcription (M6) ---

    def _save_project_atomic(pdir: Path, proj: ProjectSpec) -> None:
        pj = pdir / "project.json"
        tmp = pj.with_suffix(".json.tmp")
        tmp.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(pj)

    @app.post("/api/projects/{project_id}/audio/upload", status_code=202)
    async def upload_audio_track(
        project_id: str,
        file: UploadFile = File(...),
        name: str | None = Form(default=None),
    ) -> dict[str, Any]:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

        pdir = project_store.project_dir(project_id)
        try:
            track = import_audio_bytes(
                project_dir=pdir,
                data=data,
                original_filename=file.filename or "audio.wav",
                name=name,
                ffmpeg_exe=cfg.paths.ffmpeg_exe,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        project.audio_tracks.append(track)
        _save_project_atomic(pdir, project)
        event_hub.publish(
            project_id,
            {"type": "audio_updated", "project_id": project_id, "track": track.model_dump(), "analysis": None},
        )
        runner = job_manager.get_runner(project_id)
        job = runner.enqueue(
            kind="analyze_audio",
            target_key=f"audio:{track.id}",
            payload={"track_id": track.id},
            priority=45,
        )
        return {"track": track.model_dump(), "job": job.model_dump()}

    @app.post("/api/projects/{project_id}/audio/demo-beat", status_code=202)
    def generate_demo_beat(project_id: str) -> dict[str, Any]:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        pdir = project_store.project_dir(project_id)
        tid = sanitize_track_id("western_demo_beat")
        out_wav = pdir / "audio" / f"{tid}.wav"
        generate_demo_western_beat_wav(out_wav, duration_sec=18.0, bpm=96.0)
        track = AudioTrackRef(
            id=tid,
            name="Western Demo Beat (96 BPM)",
            wav_path=f"audio/{tid}.wav",
            duration_sec=18.0,
        )
        project.audio_tracks.append(track)
        _save_project_atomic(pdir, project)
        event_hub.publish(
            project_id,
            {"type": "audio_updated", "project_id": project_id, "track": track.model_dump(), "analysis": None},
        )
        runner = job_manager.get_runner(project_id)
        job = runner.enqueue(
            kind="analyze_audio",
            target_key=f"audio:{track.id}",
            payload={"track_id": track.id},
            priority=45,
        )
        return {"track": track.model_dump(), "job": job.model_dump()}

    @app.get("/api/projects/{project_id}/audio/{track_id}/analysis", response_model=AudioAnalysis)
    def get_audio_analysis(project_id: str, track_id: str) -> AudioAnalysis:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        track = next((t for t in project.audio_tracks if t.id == track_id), None)
        if track is None or not track.analysis_path:
            raise HTTPException(status_code=404, detail=f"Analysis not found for track '{track_id}'.")
        analysis_file = project_store.project_dir(project_id) / track.analysis_path
        if not analysis_file.exists():
            raise HTTPException(status_code=404, detail=f"Analysis file missing for track '{track_id}'.")
        return AudioAnalysis.model_validate_json(analysis_file.read_text(encoding="utf-8"))

    @app.patch("/api/projects/{project_id}/audio/{track_id}", response_model=AudioTrackRef)
    def update_audio_track(project_id: str, track_id: str, req: UpdateAudioTrackRequest) -> AudioTrackRef:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        updates = req.model_dump(exclude_none=True)
        updated: AudioTrackRef | None = None
        new_tracks: list[AudioTrackRef] = []
        for t in project.audio_tracks:
            if t.id == track_id:
                updated = t.model_copy(update=updates)
                new_tracks.append(updated)
            else:
                new_tracks.append(t)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Audio track '{track_id}' not found.")

        project.audio_tracks = new_tracks
        pdir = project_store.project_dir(project_id)
        _save_project_atomic(pdir, project)

        analysis_dump = None
        if updated.analysis_path and (pdir / updated.analysis_path).exists():
            try:
                analysis_dump = json.loads((pdir / updated.analysis_path).read_text(encoding="utf-8"))
            except Exception:
                analysis_dump = None
        event_hub.publish(
            project_id,
            {
                "type": "audio_updated",
                "project_id": project_id,
                "track": updated.model_dump(),
                "analysis": analysis_dump,
            },
        )
        return updated

    @app.delete("/api/projects/{project_id}/audio/{track_id}")
    def delete_audio_track(project_id: str, track_id: str) -> dict[str, Any]:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        target = next((t for t in project.audio_tracks if t.id == track_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Audio track '{track_id}' not found.")

        pdir = project_store.project_dir(project_id)
        for rel in (target.wav_path, target.analysis_path):
            if rel:
                f = pdir / rel
                if f.exists():
                    f.unlink(missing_ok=True)
        project.audio_tracks = [t for t in project.audio_tracks if t.id != track_id]
        _save_project_atomic(pdir, project)
        event_hub.publish(
            project_id,
            {"type": "audio_deleted", "project_id": project_id, "track_id": track_id},
        )
        return {"deleted": True, "track_id": track_id}

    @app.post("/api/projects/{project_id}/voice/transcribe")
    async def transcribe_voice_endpoint(
        project_id: str,
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        try:
            pdir = project_store.project_dir(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not (pdir / "project.json").exists():
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")

        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Uploaded voice recording is empty.")

        drafts_dir = pdir / "audio" / "voice_drafts"
        drafts_dir.mkdir(parents=True, exist_ok=True)
        ext = Path(file.filename or "note.webm").suffix.lower()
        if ext not in (".wav", ".webm", ".ogg", ".mp3", ".m4a"):
            ext = ".webm"
        fname = f"voice_{uuid.uuid4().hex[:10]}{ext}"
        saved_path = drafts_dir / fname
        saved_path.write_bytes(data)
        rel_path = f"audio/voice_drafts/{fname}"

        res = transcribe_audio_file(
            audio_path=saved_path,
            whisper_cli_exe=cfg.paths.whisper_cli_exe,
            whisper_model_path=cfg.paths.whisper_model_path,
            repo_root=default_repo_root(),
            ffmpeg_exe=cfg.paths.ffmpeg_exe,
            mock_mode=mock_agy,
        )
        return {
            "succeeded": res.succeeded,
            "available": res.available,
            "transcript": res.transcript,
            "engine": res.engine,
            "error": res.error,
            "voice_rel_path": rel_path,
        }

    # --- Director Chat (M4) ---

    def _read_chat_file(pdir: Path) -> dict[str, Any]:
        chat_file = pdir / "chat_history.json"
        if not chat_file.exists():
            return {"conversation_id": None, "messages": []}
        try:
            return json.loads(chat_file.read_text(encoding="utf-8"))
        except Exception:
            return {"conversation_id": None, "messages": []}

    @app.get("/api/projects/{project_id}/chat")
    def get_director_chat(project_id: str) -> dict[str, Any]:
        try:
            pdir = project_store.project_dir(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not (pdir / "project.json").exists():
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
        return _read_chat_file(pdir)

    @app.post("/api/projects/{project_id}/chat", status_code=202)
    def post_director_chat(project_id: str, req: DirectorChatRequest) -> dict[str, Any]:
        try:
            pdir = project_store.project_dir(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not (pdir / "project.json").exists():
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
        text = req.message.strip()
        if not text:
            raise HTTPException(status_code=400, detail="Message cannot be empty.")

        data = _read_chat_file(pdir)
        user_msg = {
            "id": f"msg_{uuid.uuid4().hex[:10]}",
            "role": "user",
            "text": text,
            "job_id": None,
            "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        messages = list(data.get("messages", []))
        messages.append(user_msg)
        data["messages"] = messages
        chat_file = pdir / "chat_history.json"
        tmp = chat_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(chat_file)

        event_hub.publish(
            project_id,
            {
                "type": "chat_message",
                "project_id": project_id,
                "message": user_msg,
                "conversation_id": data.get("conversation_id"),
            },
        )

        plugin_hint = ", ".join(p.plugin_id for p in req.selected_plugins) or "none"
        skill_prefix = (
            "Follow `cgi-author-plugin` skill to author or revise a reusable plugin in "
            f"{resolved_kit_root / 'blender_addons'} and smoke-test it headlessly."
            if req.author_plugin_request
            else "Act as the CGIStudio director assistant using `cgi-studio-kit` references."
        )
        prompt = (
            f"{skill_prefix}\n\n"
            f"Project: {project_id}\n"
            f"Selected plugins: {plugin_hint}\n\n"
            f"Director message:\n{text}"
        )
        runner = job_manager.get_runner(project_id)
        job_kind: JobKind = "agent_author_plugin" if req.author_plugin_request else "agent_chat"
        job = runner.enqueue(
            kind=job_kind,
            target_key="chat:director",
            payload={
                "prompt": prompt,
                "conversation_id": data.get("conversation_id"),
            },
            priority=55,
        )
        return {"message": user_msg, "job": job.model_dump()}

    @app.post("/api/projects/seed/crow-in-the-saloon", response_model=ProjectSpec)
    def seed_crow_saloon() -> ProjectSpec:
        return seed_crow_in_the_saloon(project_store, default_repo_root())

    @app.get("/api/projects/{project_id}/files/{file_path:path}")
    def serve_project_file(project_id: str, file_path: str) -> FileResponse:
        try:
            target = project_store.resolve_project_file(project_id, file_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: '{file_path}'.")
        media_type = _MIME_MAP.get(target.suffix.lower())
        return FileResponse(path=str(target), media_type=media_type)

    @app.post("/api/projects/{project_id}/assets/{asset_id}/build", response_model=JobRecord, status_code=202)
    def enqueue_asset_build(project_id: str, asset_id: str) -> JobRecord:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        asset = next((a for a in project.assets if a.id == asset_id), None)
        if asset is None:
            raise HTTPException(status_code=404, detail=f"Asset '{asset_id}' not found.")
        runner = job_manager.get_runner(project_id)
        return runner.enqueue(
            kind="build_asset",
            target_key=f"asset:{asset_id}",
            payload={"asset": asset.model_dump()},
            priority=50,
        )

    @app.post("/api/projects/{project_id}/annotations/asset-snapshot", status_code=202)
    def create_asset_snapshot_annotation(
        project_id: str, req: AssetSnapshotAnnotationRequest
    ) -> dict[str, Any]:
        try:
            project = project_store.get_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not any(a.id == req.asset_id for a in project.assets):
            raise HTTPException(status_code=404, detail=f"Asset '{req.asset_id}' not found.")

        pdir = project_store.project_dir(project_id)
        packet: AnnotationPacket = save_asset_snapshot_annotation(
            project_dir=pdir,
            project_id=project_id,
            asset_id=req.asset_id,
            instruction_text=req.instruction_text,
            snapshot_data_url=req.snapshot_data_url,
            strokes=req.drawn_strokes_json,
            selected_plugins=req.selected_plugins,
            author_plugin_request=req.author_plugin_request,
        )
        runner = job_manager.get_runner(project_id)
        plugin_list = ", ".join(p.plugin_id for p in req.selected_plugins) or "none"
        prompt = (
            f"Apply director asset annotation {packet.annotation_id} to asset '{req.asset_id}' "
            f"using packet at {packet.annotation_id}/packet.json and image {packet.annotated_frame_path}. "
            f"Selected plugins: {plugin_list}. Instruction: {req.instruction_text}"
        )
        job = runner.enqueue(
            kind="agent_annotate",
            target_key=f"asset:{req.asset_id}",
            payload={
                "annotation_id": packet.annotation_id,
                "asset_id": req.asset_id,
                "prompt": prompt,
            },
            priority=60,
        )
        return {"annotation": packet.model_dump(), "job": job.model_dump()}

    @app.put("/api/projects/{project_id}/shots/{shot_id}/spec", response_model=ShotSpec)
    def put_shot_spec(project_id: str, shot_id: str, shot_spec: ShotSpec) -> ShotSpec:
        if shot_spec.shot_id != shot_id:
            raise HTTPException(status_code=400, detail="shot_id in path must match body.")
        try:
            return project_store.save_shot_spec(project_id, shot_spec)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Job Queue & Logs ---

    @app.get("/api/projects/{project_id}/jobs", response_model=list[JobRecord])
    def list_jobs(project_id: str, status: JobStatus | None = Query(default=None)) -> list[JobRecord]:
        try:
            runner = job_manager.get_runner(project_id)
            return runner.store.list_jobs(status=status)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/jobs", response_model=JobRecord, status_code=202)
    def enqueue_job(project_id: str, req: EnqueueJobRequest) -> JobRecord:
        try:
            runner = job_manager.get_runner(project_id)
            return runner.enqueue(
                kind=req.kind,
                target_key=req.target_key,
                payload=req.payload,
                priority=req.priority,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/projects/{project_id}/jobs/history")
    def clear_job_history(project_id: str) -> dict[str, Any]:
        try:
            runner = job_manager.get_runner(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        cleared = runner.store.clear_finished()
        event_hub.publish(
            project_id,
            {
                "type": "snapshot",
                "project_id": project_id,
                "jobs": [j.model_dump() for j in runner.store.list_jobs()],
            },
        )
        return {"cleared": cleared}

    @app.get("/api/projects/{project_id}/jobs/{job_id}", response_model=JobRecord)
    def get_job(project_id: str, job_id: str) -> JobRecord:
        try:
            runner = job_manager.get_runner(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        record = runner.store.get(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return record

    @app.get("/api/projects/{project_id}/jobs/{job_id}/log")
    def get_job_log(project_id: str, job_id: str) -> dict[str, str]:
        try:
            runner = job_manager.get_runner(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if runner.store.get(job_id) is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return {"job_id": job_id, "log": runner.read_log(job_id)}

    @app.post("/api/projects/{project_id}/jobs/{job_id}/cancel")
    def cancel_job(project_id: str, job_id: str) -> dict[str, Any]:
        try:
            runner = job_manager.get_runner(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        before = runner.store.get(job_id)
        if before is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        after = runner.cancel(job_id)
        canceled = after is not None and after.status == "canceled" and before.status in ("queued", "running")
        return {"canceled": canceled, "job": after.model_dump() if after else None}

    # --- WebSocket Live Events ---

    @app.websocket("/ws/projects/{project_id}")
    async def project_events_ws(websocket: WebSocket, project_id: str) -> None:
        try:
            runner = job_manager.get_runner(project_id)
        except (ValueError, FileNotFoundError):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        subscriber = event_hub.subscribe(project_id)
        _loop, queue = subscriber
        try:
            jobs_snapshot = [j.model_dump() for j in runner.store.list_jobs()]
            await websocket.send_json(
                {"type": "snapshot", "project_id": project_id, "jobs": jobs_snapshot}
            )
            while True:
                event = await queue.get()
                await websocket.send_json(event)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            event_hub.unsubscribe(project_id, subscriber)

    return app


app = create_app()
