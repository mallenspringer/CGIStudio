"""CGIStudio FastAPI local daemon (M0 + M1)."""

from __future__ import annotations

import asyncio
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import RenderTierConfig, StudioConfig, load_studio_config
from .contracts import (
    JobKind,
    JobRecord,
    JobStatus,
    PluginManifest,
    ProjectSpec,
    RenderBackendName,
    SceneSpec,
    ShotSpec,
    ShotSummary,
)
from .services.job_runner import EventHub, JobHandler, JobManager
from .services.plugin_discovery import PluginDiscoveryResult, PluginDiscoveryService
from .services.project_store import ProjectStore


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
        return {
            "status": "ok",
            "app": "CGIStudio",
            "milestone": "M0",
            "capabilities": ["projects", "plugins", "job_queue", "websocket"],
            "tools": {
                "blender": _check_executable(cfg.paths.blender_exe),
                "ffmpeg": _check_executable(cfg.paths.ffmpeg_exe),
                "ffprobe": _check_executable(cfg.paths.ffprobe_exe),
                "agy": _check_executable(cfg.paths.agy_cli_exe),
                "cgi_studio_kit": {"path": str(resolved_kit_root), "available": resolved_kit_root.exists()},
            },
        }

    @app.get("/api/config/tiers")
    def get_tiers() -> dict[str, RenderTierConfig]:
        return cfg.render_tiers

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
