"""Configuration loader for CGIStudio (defaults + optional local overrides)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class PathsConfig(BaseModel):
    blender_exe: str
    ffmpeg_exe: str = "ffmpeg"
    ffprobe_exe: str = "ffprobe"
    godot_console_exe: str = "Godot_console.exe"
    agy_cli_exe: str = "agy"
    whisper_cli_exe: str = "whisper-cli"
    whisper_model_path: str = "tools/whisper/ggml-base.en.bin"
    cgi_studio_kit_root: str
    game_studio_kit_root: str | None = None
    projects_root: str = "~/CGIProjects"


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    backend_port: int = 8420
    frontend_port: int = 5173


class RenderTierConfig(BaseModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: int = Field(default=24, gt=0)
    engine: str
    samples: int = Field(gt=0)
    cycles_device: str | None = None
    adaptive_threshold: float | None = None
    use_denoising: bool = False
    enable_volumetrics: bool = False
    enable_compositor: bool = False
    proxy_gop: int = Field(default=6, gt=0)


class StudioConfig(BaseModel):
    schema_version: int = 1
    paths: PathsConfig
    server: ServerConfig = Field(default_factory=ServerConfig)
    render_tiers: dict[str, RenderTierConfig]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def default_repo_root() -> Path:
    # backend/app/config.py -> repo root is two levels up
    return Path(__file__).resolve().parents[2]


def load_studio_config(repo_root: Path | None = None) -> StudioConfig:
    """Load config/studio.defaults.json merged with optional config/studio.local.json."""
    root = repo_root or default_repo_root()
    defaults_path = root / "config" / "studio.defaults.json"
    if not defaults_path.exists():
        raise FileNotFoundError(f"Missing studio defaults config: {defaults_path}")

    raw: dict[str, Any] = json.loads(defaults_path.read_text(encoding="utf-8-sig"))

    local_path = root / "config" / "studio.local.json"
    if local_path.exists():
        local_raw = json.loads(local_path.read_text(encoding="utf-8-sig"))
        if isinstance(local_raw, dict):
            raw = _deep_merge(raw, local_raw)

    config = StudioConfig.model_validate(raw)
    config.paths.projects_root = str(Path(config.paths.projects_root).expanduser())
    return config
