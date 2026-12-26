"""Pluggable RenderBackend protocol (Blender first; Godot 4.7 Movie Maker in M8)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from ..config import RenderTierConfig
from ..contracts import AssetSpec, ShotSpec


@dataclass(frozen=True)
class AssetBuildResult:
    succeeded: bool
    exit_code: int
    blend_path: Path | None = None
    glb_path: Path | None = None
    error: str | None = None


@dataclass(frozen=True)
class ShotRenderResult:
    succeeded: bool
    exit_code: int
    frames_dir: Path | None = None
    proxy_mp4_path: Path | None = None
    frame_count: int = 0
    error: str | None = None


class RenderBackend(Protocol):
    name: str

    def build_asset(
        self,
        asset: AssetSpec,
        kit_root: Path,
        log_cb: Callable[[str], None],
    ) -> AssetBuildResult: ...

    def render_shot(
        self,
        shot: ShotSpec,
        tier: RenderTierConfig,
        kit_root: Path,
        progress_cb: Callable[[float, str], None],
        cancel_event: threading.Event,
    ) -> ShotRenderResult: ...
