"""Blender 5.2+ headless RenderBackend implementation and ffmpeg proxy helpers."""

from __future__ import annotations

import json
import re
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from ..config import RenderTierConfig
from ..contracts import AssetSpec, ShotSpec
from .render_backend import AssetBuildResult, ShotRenderResult


_FRAME_RE = re.compile(r"Fra:(\d+)")


def _terminate_tree(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()


def encode_proxy_mp4(
    frames_dir: Path,
    out_mp4: Path,
    fps: int = 24,
    gop: int = 6,
    ffmpeg_exe: str = "ffmpeg",
) -> Path:
    """Encode PNG sequence frame_%04d.png into short-GOP H.264 MP4 for exact NLE scrubbing."""
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    frame_pattern = str(Path(frames_dir) / "frame_%04d.png")

    cmd = [
        ffmpeg_exe,
        "-y",
        "-framerate",
        str(fps),
        "-i",
        frame_pattern,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-g",
        str(gop),
        "-keyint_min",
        str(gop),
        "-sc_threshold",
        "0",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg encode failed ({proc.returncode}): {proc.stderr.strip()}")
    return out_mp4


def probe_video(video_path: Path, ffprobe_exe: str = "ffprobe") -> dict[str, Any]:
    """Return parsed ffprobe JSON metadata for the primary video stream and container."""
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-count_frames",
        "-show_entries",
        "stream=width,height,codec_name,avg_frame_rate,nb_read_frames",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


class BlenderBackend:
    """Headless Blender 5.2+ renderer satisfying RenderBackend protocol."""

    name: str = "blender"

    def __init__(
        self,
        blender_exe: str,
        ffmpeg_exe: str = "ffmpeg",
        ffprobe_exe: str = "ffprobe",
        project_root: Path | None = None,
    ) -> None:
        self.blender_exe = blender_exe
        self.ffmpeg_exe = ffmpeg_exe
        self.ffprobe_exe = ffprobe_exe
        self.project_root = Path(project_root) if project_root is not None else Path.cwd()

    def build_asset(
        self,
        asset: AssetSpec,
        kit_root: Path,
        log_cb: Callable[[str], None],
    ) -> AssetBuildResult:
        script_path = self.project_root / asset.script_path
        out_blend = self.project_root / (asset.blend_path or f"assets/{asset.id}/{asset.id}.blend")
        out_glb = self.project_root / (asset.glb_path or f"assets/{asset.id}/{asset.id}.glb")
        out_blend.parent.mkdir(parents=True, exist_ok=True)
        out_glb.parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            self.blender_exe,
            "--background",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            "--out-blend",
            str(out_blend),
            "--out-glb",
            str(out_glb),
            "--kit",
            str(kit_root),
        ]

        proc = subprocess.Popen(
            cmd,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(self.project_root),
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            log_cb(line.rstrip("\r\n"))
        exit_code = proc.wait()

        if exit_code != 0:
            return AssetBuildResult(
                succeeded=False,
                exit_code=exit_code,
                blend_path=out_blend if out_blend.exists() else None,
                glb_path=out_glb if out_glb.exists() else None,
                error=f"Blender asset build exited with code {exit_code}.",
            )
        return AssetBuildResult(
            succeeded=True,
            exit_code=0,
            blend_path=out_blend,
            glb_path=out_glb,
        )

    def render_script_to_proxy(
        self,
        script_path: Path,
        tier: RenderTierConfig,
        frames_dir: Path,
        out_mp4: Path,
        kit_root: Path,
        total_frames: int,
        progress_cb: Callable[[float, str], None],
        cancel_event: threading.Event,
        shot_spec_path: Path | None = None,
        extra_args: list[str] | None = None,
    ) -> ShotRenderResult:
        """Execute a Blender headless shot script, stream Fra:X progress, and encode short-GOP MP4."""
        frames_dir = Path(frames_dir)
        frames_dir.mkdir(parents=True, exist_ok=True)
        tier_file = frames_dir / "_tier_config.json"
        tier_file.write_text(tier.model_dump_json(indent=2), encoding="utf-8")

        cmd = [
            self.blender_exe,
            "--background",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            "--tier-config",
            str(tier_file),
            "--frames-dir",
            str(frames_dir),
            "--kit",
            str(kit_root),
        ]
        if shot_spec_path is not None:
            cmd.extend(["--shot", str(shot_spec_path)])
        if extra_args:
            cmd.extend(extra_args)

        proc = subprocess.Popen(
            cmd,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(self.project_root),
        )
        assert proc.stdout is not None

        last_progress = 0.0
        tail_lines: list[str] = []
        for raw_line in proc.stdout:
            if cancel_event.is_set():
                _terminate_tree(proc)
                return ShotRenderResult(
                    succeeded=False,
                    exit_code=-1,
                    frames_dir=frames_dir,
                    error="Render canceled.",
                )

            line = raw_line.rstrip("\r\n")
            tail_lines.append(line)
            if len(tail_lines) > 30:
                tail_lines.pop(0)

            match = _FRAME_RE.search(line)
            if match and total_frames > 0:
                frame_num = int(match.group(1))
                last_progress = max(0.0, min(1.0, frame_num / float(total_frames)))
            progress_cb(last_progress, line)

        exit_code = proc.wait()
        if exit_code != 0:
            return ShotRenderResult(
                succeeded=False,
                exit_code=exit_code,
                frames_dir=frames_dir,
                error=f"Blender render exited with code {exit_code}. Tail: " + " | ".join(tail_lines[-5:]),
            )

        pngs = sorted(frames_dir.glob("frame_*.png"))
        if not pngs:
            return ShotRenderResult(
                succeeded=False,
                exit_code=1,
                frames_dir=frames_dir,
                error="Blender succeeded but produced no frame_*.png files.",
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

        progress_cb(1.0, f"Encoded proxy MP4: {mp4}")
        return ShotRenderResult(
            succeeded=True,
            exit_code=0,
            frames_dir=frames_dir,
            proxy_mp4_path=mp4,
            frame_count=len(pngs),
        )

    def render_shot(
        self,
        shot: ShotSpec,
        tier: RenderTierConfig,
        kit_root: Path,
        progress_cb: Callable[[float, str], None],
        cancel_event: threading.Event,
    ) -> ShotRenderResult:
        shot_dir = self.project_root / "shots" / shot.shot_id
        script_path = shot_dir / f"render_{shot.shot_id}.py"
        spec_path = shot_dir / "shot.json"
        frames_dir = shot_dir / "frames" / "blocking"
        out_mp4 = shot_dir / "proxy_blocking.mp4"
        return self.render_script_to_proxy(
            script_path=script_path,
            tier=tier,
            frames_dir=frames_dir,
            out_mp4=out_mp4,
            kit_root=kit_root,
            total_frames=shot.duration_frames,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            shot_spec_path=spec_path if spec_path.exists() else None,
        )
