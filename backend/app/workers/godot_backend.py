"""Godot 4.7+ Forward+ Movie Maker RenderBackend adapter (M8)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from ..config import RenderTierConfig
from ..contracts import AssetSpec, ShotSpec
from .blender_backend import _terminate_tree, encode_proxy_mp4, estimate_eta_sec
from .render_backend import AssetBuildResult, ShotRenderResult


_GODOT_FRAME_RE = re.compile(r"GODOT_FRAME:(\d+)/(\d+)")


_STAGE_RUNNER_GD = r'''extends Node3D
## Runtime GLB stage loader and deterministic Movie Maker camera rig for CGIStudio.

const StageHelper = preload("res://addons/godot_western_stage/stage_helper.gd")

var _cam: Camera3D = null
var _frame: int = 0
var _total_frames: int = 24
var _start_pos: Vector3 = Vector3(0.0, 1.8, 5.4)
var _end_pos: Vector3 = Vector3(0.0, 1.6, 4.1)
var _target: Vector3 = Vector3(0.0, 1.15, 0.0)
var _movement: String = "slow_dolly_in"


func _parse_arg(flag: String, fallback: String = "") -> String:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size() - 1):
		if args[i] == flag:
			return args[i + 1]
	return fallback


func _load_glb(glb_path: String) -> void:
	if not FileAccess.file_exists(glb_path):
		push_warning("GLB missing: " + glb_path)
		return
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(glb_path, state)
	if err != OK:
		push_warning("GLTFDocument failed (%d) for %s" % [err, glb_path])
		return
	var root_node := doc.generate_scene(state)
	if root_node != null:
		add_child(root_node)


func _ready() -> void:
	var config_path := _parse_arg("--config", "")
	var cfg: Dictionary = {}
	if config_path != "" and FileAccess.file_exists(config_path):
		var raw := FileAccess.get_file_as_string(config_path)
		var parsed = JSON.parse_string(raw)
		if parsed is Dictionary:
			cfg = parsed

	_total_frames = maxi(1, int(cfg.get("total_frames", 24)))
	var focal_mm: float = float(cfg.get("focal_length_mm", 35.0))
	var exposure: float = float(cfg.get("exposure", 0.0))
	var rim_boost: float = float(cfg.get("rim_boost", 1.3))
	_movement = str(cfg.get("movement", "slow_dolly_in"))

	var glb_paths: Array = cfg.get("glb_paths", [])
	for p in glb_paths:
		_load_glb(str(p))

	StageHelper.apply_saloon_atmosphere(self, {
		"exposure": exposure,
		"rim_boost": rim_boost,
		"fog_density": 0.015 if bool(cfg.get("enable_volumetrics", false)) else 0.0,
	})
	_cam = StageHelper.setup_stage_camera(self, _start_pos, _target, {"focal_length_mm": focal_mm})
	print("GODOT_STAGE_READY frames=%d glbs=%d" % [_total_frames, glb_paths.size()])


func _process(_delta: float) -> void:
	_frame += 1
	if _cam != null:
		var t: float = clampf(float(_frame - 1) / float(maxi(1, _total_frames - 1)), 0.0, 1.0)
		if _movement == "static":
			_cam.position = _start_pos
		elif _movement == "slow_orbit":
			var angle: float = lerpf(-0.28, 0.28, t)
			var dist: float = _start_pos.distance_to(_target)
			_cam.position = _target + Vector3(sin(angle) * dist, _start_pos.y - _target.y, cos(angle) * dist)
		else:
			_cam.position = _start_pos.lerp(_end_pos, t)
		_cam.look_at(_target, Vector3.UP)
	print("GODOT_FRAME:%d/%d" % [_frame, _total_frames])
'''


_STAGE_TSCN = """[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/stage_runner.gd" id="1_runner"]

[node name="StageRoot" type="Node3D"]
script = ExtResource("1_runner")
"""


def ensure_godot_stage_project(
    stage_dir: Path,
    kit_root: Path,
    width: int,
    height: int,
    fps: int = 24,
) -> Path:
    """Create or refresh a minimal Godot 4.7 Forward+ stage project for Movie Maker rendering."""
    stage_dir = Path(stage_dir)
    (stage_dir / "scenes").mkdir(parents=True, exist_ok=True)
    (stage_dir / "scripts").mkdir(parents=True, exist_ok=True)
    addon_dst = stage_dir / "addons" / "godot_western_stage"
    addon_dst.mkdir(parents=True, exist_ok=True)

    # Copy shared stage helper from cgi-studio-kit so Godot loads it cleanly via res://addons/
    kit_helper = Path(kit_root) / "godot_plugins" / "godot_western_stage" / "stage_helper.gd"
    if kit_helper.exists():
        shutil.copy2(kit_helper, addon_dst / "stage_helper.gd")

    project_godot = f"""config_version=5

[application]

config/name="CGIStudio Godot Stage"
run/main_scene="res://scenes/stage.tscn"
config/features=PackedStringArray("4.7", "Forward Plus")

[display]

window/size/viewport_width={int(width)}
window/size/viewport_height={int(height)}
window/size/resizable=false

[physics]

common/physics_ticks_per_second={int(fps)}

[rendering]

renderer/rendering_method="forward_plus"
anti_aliasing/quality/msaa_3d=2
"""
    (stage_dir / "project.godot").write_text(project_godot, encoding="utf-8")
    (stage_dir / "scenes" / "stage.tscn").write_text(_STAGE_TSCN, encoding="utf-8")
    (stage_dir / "scripts" / "stage_runner.gd").write_text(_STAGE_RUNNER_GD, encoding="utf-8")
    return stage_dir


def _normalize_godot_frames(frames_dir: Path) -> list[Path]:
    """Rename Godot Movie Maker PNG outputs (frame_00000000.png...) to frame_0001.png.. for ffmpeg."""
    pngs = sorted(frames_dir.glob("*.png"))
    if not pngs:
        return []
    # Move to temporary names first to prevent overwriting during renumbering
    tmp_paths: list[Path] = []
    for idx, src in enumerate(pngs):
        tmp = frames_dir / f".__norm_{idx:06d}.png"
        src.replace(tmp)
        tmp_paths.append(tmp)
    normalized: list[Path] = []
    for idx, tmp in enumerate(tmp_paths, start=1):
        dst = frames_dir / f"frame_{idx:04d}.png"
        tmp.replace(dst)
        normalized.append(dst)
    return normalized


class GodotBackend:
    """Headless/Movie Maker Godot 4.7+ renderer satisfying RenderBackend protocol."""

    name: str = "godot"

    def __init__(
        self,
        godot_exe: str,
        ffmpeg_exe: str = "ffmpeg",
        ffprobe_exe: str = "ffprobe",
        project_root: Path | None = None,
    ) -> None:
        self.godot_exe = godot_exe
        self.ffmpeg_exe = ffmpeg_exe
        self.ffprobe_exe = ffprobe_exe
        self.project_root = Path(project_root) if project_root is not None else Path.cwd()

    def build_asset(
        self,
        asset: AssetSpec,
        kit_root: Path,
        log_cb: Callable[[str], None],
    ) -> AssetBuildResult:
        _ = kit_root
        glb_path = self.project_root / (asset.glb_path or f"assets/{asset.id}/{asset.id}.glb")
        if glb_path.exists():
            log_cb(f"GodotBackend reuses exported GLB: {glb_path}")
            return AssetBuildResult(succeeded=True, exit_code=0, glb_path=glb_path)
        return AssetBuildResult(
            succeeded=False,
            exit_code=1,
            error=f"GodotBackend expects a pre-built GLB asset at {glb_path}. Build it with Blender first.",
        )

    def render_shot(
        self,
        shot: ShotSpec,
        tier: RenderTierConfig,
        kit_root: Path,
        progress_cb: Callable[[float, str], None],
        cancel_event: threading.Event,
        tier_name: str = "blocking",
        max_frames: int | None = None,
        resume: bool = False,
    ) -> ShotRenderResult:
        _ = resume
        shot_dir = self.project_root / "shots" / shot.shot_id
        frames_dir = shot_dir / "frames" / tier_name
        if frames_dir.exists():
            shutil.rmtree(frames_dir)
        frames_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = shot_dir / f"proxy_{tier_name}.mp4"

        stage_dir = ensure_godot_stage_project(
            self.project_root / "godot_stage",
            kit_root=kit_root,
            width=tier.width,
            height=tier.height,
            fps=tier.fps,
        )

        glb_paths: list[str] = []
        for asset_id in shot.asset_refs:
            candidate = self.project_root / "assets" / asset_id / f"{asset_id}.glb"
            if candidate.exists():
                glb_paths.append(str(candidate))

        total_frames = (
            min(shot.duration_frames, int(max_frames))
            if (max_frames is not None and max_frames > 0)
            else shot.duration_frames
        )
        cfg_file = frames_dir / "_godot_shot_config.json"
        cfg_file.write_text(
            json.dumps(
                {
                    "shot_id": shot.shot_id,
                    "total_frames": total_frames,
                    "focal_length_mm": shot.camera.focal_length_mm,
                    "movement": shot.camera.movement,
                    "exposure": shot.grading.exposure,
                    "rim_boost": shot.lighting.rim_boost,
                    "enable_volumetrics": tier.enable_volumetrics,
                    "glb_paths": glb_paths,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        movie_out = frames_dir / "frame_.png"
        cmd = [
            self.godot_exe,
            "--path",
            str(stage_dir),
            "--write-movie",
            str(movie_out),
            "--fixed-fps",
            str(tier.fps),
            "--quit-after",
            str(total_frames),
            "--resolution",
            f"{tier.width}x{tier.height}",
            "--",
            "--config",
            str(cfg_file),
        ]

        proc = subprocess.Popen(
            cmd,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(stage_dir),
        )
        assert proc.stdout is not None

        last_progress = 0.0
        tail_lines: list[str] = []
        started = time.monotonic()
        for raw_line in proc.stdout:
            if cancel_event.is_set():
                _terminate_tree(proc)
                return ShotRenderResult(
                    succeeded=False,
                    exit_code=-1,
                    frames_dir=frames_dir,
                    error="Godot render canceled.",
                )
            line = raw_line.rstrip("\r\n")
            tail_lines.append(line)
            if len(tail_lines) > 30:
                tail_lines.pop(0)

            match = _GODOT_FRAME_RE.search(line)
            if match:
                cur = int(match.group(1))
                tot = max(1, int(match.group(2)))
                last_progress = max(0.0, min(1.0, cur / float(tot)))
                eta = estimate_eta_sec(time.monotonic() - started, cur, tot)
                if eta is not None:
                    line = f"{line} [ETA {int(round(eta))}s]"
            progress_cb(last_progress, line)

        exit_code = proc.wait()
        if exit_code != 0:
            return ShotRenderResult(
                succeeded=False,
                exit_code=exit_code,
                frames_dir=frames_dir,
                error=f"Godot render exited with code {exit_code}. Tail: " + " | ".join(tail_lines[-5:]),
            )

        pngs = _normalize_godot_frames(frames_dir)
        if not pngs:
            return ShotRenderResult(
                succeeded=False,
                exit_code=1,
                frames_dir=frames_dir,
                error=f"Godot Movie Maker produced no PNG frames in {frames_dir}. Tail: " + " | ".join(tail_lines[-5:]),
            )

        try:
            mp4 = encode_proxy_mp4(
                frames_dir=frames_dir,
                out_mp4=out_mp4,
                fps=tier.fps,
                gop=tier.proxy_gop,
                ffmpeg_exe=self.ffmpeg_exe,
            )
        except Exception as exc:
            return ShotRenderResult(
                succeeded=False,
                exit_code=1,
                frames_dir=frames_dir,
                frame_count=len(pngs),
                error=str(exc),
            )

        progress_cb(1.0, f"Encoded Godot proxy MP4: {mp4}")
        return ShotRenderResult(
            succeeded=True,
            exit_code=0,
            frames_dir=frames_dir,
            proxy_mp4_path=mp4,
            frame_count=len(pngs),
        )
