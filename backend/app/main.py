"""CGIStudio FastAPI local daemon (M0 Bootstrap)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import RenderTierConfig, StudioConfig, load_studio_config


def _check_executable(exe: str) -> dict[str, Any]:
    p = Path(exe)
    if p.is_absolute():
        return {"path": exe, "available": p.exists()}
    resolved = shutil.which(exe)
    return {"path": resolved or exe, "available": resolved is not None}


def create_app(config: StudioConfig | None = None) -> FastAPI:
    cfg = config or load_studio_config()
    app = FastAPI(title="CGIStudio Daemon", version="0.1.0")
    app.state.config = cfg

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

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        kit_path = Path(cfg.paths.cgi_studio_kit_root)
        return {
            "status": "ok",
            "app": "CGIStudio",
            "milestone": "M0",
            "tools": {
                "blender": _check_executable(cfg.paths.blender_exe),
                "ffmpeg": _check_executable(cfg.paths.ffmpeg_exe),
                "ffprobe": _check_executable(cfg.paths.ffprobe_exe),
                "agy": _check_executable(cfg.paths.agy_cli_exe),
                "cgi_studio_kit": {"path": str(kit_path), "available": kit_path.exists()},
            },
        }

    @app.get("/api/config/tiers")
    def get_tiers() -> dict[str, RenderTierConfig]:
        return cfg.render_tiers

    return app


app = create_app()
