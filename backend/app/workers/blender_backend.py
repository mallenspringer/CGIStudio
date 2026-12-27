"""Blender 5.2+ headless RenderBackend implementation and ffmpeg proxy helpers."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..config import RenderTierConfig
from ..contracts import AssetSpec, ShotSpec
from .render_backend import AssetBuildResult, ShotRenderResult


_FRAME_RE = re.compile(r"Fra:(\d+)")


def estimate_eta_sec(
    elapsed_sec: float,
    done_frames: int,
    total_frames: int,
) -> float | None:
    """Estimate remaining render seconds from rolling frame throughput."""
    if done_frames <= 0 or total_frames <= done_frames or elapsed_sec <= 0.0:
        return None
    rate = elapsed_sec / float(done_frames)
    remaining = total_frames - done_frames
    return round(max(0.0, rate * remaining), 1)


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


def extract_shot_thumbnails(
    frames_dir: Path,
    out_dir: Path,
    tier_name: str,
    count: int = 3,
    thumb_size: tuple[int, int] = (192, 108),
) -> list[Path]:
    """Extract evenly spaced PNG filmstrip thumbnails from rendered frames."""
    from PIL import Image

    pngs = sorted(Path(frames_dir).glob("frame_*.png"))
    if not pngs:
        return []
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if len(pngs) == 1 or count <= 1:
        indices = [0]
    else:
        indices = [int(round(i * (len(pngs) - 1) / float(count - 1))) for i in range(count)]

    written: list[Path] = []
    for idx_out, src_idx in enumerate(indices):
        dst = out_dir / f"{tier_name}_{idx_out}.png"
        with Image.open(pngs[src_idx]) as img:
            img.convert("RGB").resize(thumb_size, Image.Resampling.LANCZOS).save(dst, format="PNG")
        written.append(dst)
    return written


_XFADE_MAP = {
    "crossfade": "fade",
    "fade_black": "fadeblack",
    "dip_white": "fadewhite",
    "wipe_left": "wipeleft",
    "wipe_right": "wiperight",
}


def assemble_project_mp4(
    clip_paths: list[Path],
    out_mp4: Path,
    width: int,
    height: int,
    fps: int = 24,
    ffmpeg_exe: str = "ffmpeg",
    audio_tracks: list[tuple[Any, ...]] | None = None,
    shot_trims: list[tuple[int, int]] | None = None,
    transitions: list[tuple[int, str, float]] | None = None,
    ffprobe_exe: str = "ffprobe",
) -> Path:
    """Concatenate ordered shot clips (with optional trims, xfade transitions, and audio) into an H.264 MP4."""
    if not clip_paths:
        raise ValueError("Cannot export project MP4 with zero clips.")

    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg_exe, "-y"]
    for clip in clip_paths:
        cmd.extend(["-i", str(clip)])

    # Normalize audio tuples: accept (wav, offset, vol) or (wav, offset, vol, trim_in, trim_out)
    valid_audio: list[tuple[Path, float, float, float, float]] = []
    for entry in audio_tracks or []:
        wav_p = Path(entry[0])
        if not wav_p.exists():
            continue
        offset_sec = float(entry[1]) if len(entry) > 1 else 0.0
        volume = float(entry[2]) if len(entry) > 2 else 1.0
        trim_in_s = float(entry[3]) if len(entry) > 3 else 0.0
        trim_out_s = float(entry[4]) if len(entry) > 4 else 0.0
        valid_audio.append((wav_p, offset_sec, volume, trim_in_s, trim_out_s))
    for wav_path, *_rest in valid_audio:
        cmd.extend(["-i", str(wav_path)])

    # Determine effective durations when trimming or computing xfade offsets
    trans_map: dict[int, tuple[str, float]] = {}
    for b_idx, kind, dur_sec in transitions or []:
        if 0 <= b_idx < len(clip_paths) - 1 and dur_sec > 0.0:
            trans_map[int(b_idx)] = (str(kind), float(dur_sec))

    need_durations = bool(trans_map) or any(ti > 0 or to > 0 for ti, to in (shot_trims or []))
    clip_durations: list[float] = []
    clip_frame_counts: list[int] = []
    if need_durations:
        for i, clip in enumerate(clip_paths):
            try:
                info = probe_video(clip, ffprobe_exe)
                stream = (info.get("streams") or [{}])[0]
                n_frames = int(stream.get("nb_read_frames") or 0)
            except Exception:
                n_frames = 0
            clip_frame_counts.append(n_frames)
            t_in, t_out = shot_trims[i] if (shot_trims and i < len(shot_trims)) else (0, 0)
            eff_frames = max(1, n_frames - t_in - t_out) if n_frames > 0 else max(1, fps)
            clip_durations.append(eff_frames / float(max(1, fps)))

    filter_parts: list[str] = []
    for i in range(len(clip_paths)):
        t_in, t_out = shot_trims[i] if (shot_trims and i < len(shot_trims)) else (0, 0)
        chain = f"[{i}:v]"
        if (t_in > 0 or t_out > 0) and clip_frame_counts:
            n_frames = clip_frame_counts[i]
            if n_frames > 0:
                end_f = max(t_in + 1, n_frames - t_out)
                chain += f"trim=start_frame={t_in}:end_frame={end_f},setpts=PTS-STARTPTS,"
            elif t_in > 0:
                chain += f"trim=start_frame={t_in},setpts=PTS-STARTPTS,"
        chain += (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps},setsar=1,format=yuv420p"
        )
        if trans_map:
            chain += ",settb=AVTB"
        filter_parts.append(f"{chain}[v{i}]")

    if trans_map and len(clip_paths) > 1:
        # Chain pairwise xfade transitions; zero-duration boundaries use tiny 1-frame fade
        prev_label = "[v0]"
        acc_dur = clip_durations[0]
        for i in range(len(clip_paths) - 1):
            next_label = f"[v{i + 1}]"
            out_label = "[outv]" if i == len(clip_paths) - 2 else f"[vx{i}]"
            kind, req_dur = trans_map.get(i, ("crossfade", 1.0 / float(max(1, fps))))
            xfade_name = _XFADE_MAP.get(kind, "fade")
            max_dur = max(0.04, min(acc_dur, clip_durations[i + 1]) * 0.85)
            eff_dur = min(max(0.04, req_dur), max_dur)
            offset = max(0.0, acc_dur - eff_dur)
            filter_parts.append(
                f"{prev_label}{next_label}xfade=transition={xfade_name}:duration={eff_dur:.4f}:offset={offset:.4f}{out_label}"
            )
            acc_dur = acc_dur + clip_durations[i + 1] - eff_dur
            prev_label = out_label
    else:
        concat_inputs = "".join(f"[v{i}]" for i in range(len(clip_paths)))
        filter_parts.append(f"{concat_inputs}concat=n={len(clip_paths)}:v=1:a=0[outv]")

    if valid_audio:
        n_video = len(clip_paths)
        audio_labels: list[str] = []
        for idx, (_wav, offset_sec, volume, trim_in_s, trim_out_s) in enumerate(valid_audio):
            delay_ms = int(round(max(0.0, offset_sec) * 1000.0))
            chain = f"[{n_video + idx}:a]"
            if trim_in_s > 0.0 or trim_out_s > 0.0:
                end_part = ""
                if trim_out_s > 0.0:
                    # Probe audio duration safely via wave if possible
                    try:
                        import wave
                        with wave.open(str(_wav), "rb") as wf:
                            wav_dur = wf.getnframes() / float(max(1, wf.getframerate()))
                        end_sec = max(trim_in_s + 0.05, wav_dur - trim_out_s)
                        end_part = f":end={end_sec:.4f}"
                    except Exception:
                        pass
                chain += f"atrim=start={trim_in_s:.4f}{end_part},asetpts=PTS-STARTPTS,"
            chain += f"aformat=sample_rates=44100:channel_layouts=stereo,volume={volume:.4f}"
            if delay_ms > 0:
                chain += f",adelay={delay_ms}|{delay_ms}"
            out_label = "[outa]" if len(valid_audio) == 1 else f"[a{idx}]"
            filter_parts.append(f"{chain}{out_label}")
            audio_labels.append(out_label)
        if len(valid_audio) > 1:
            filter_parts.append(
                f"{''.join(audio_labels)}amix=inputs={len(valid_audio)}:duration=longest:dropout_transition=0[outa]"
            )

    filter_complex = ";".join(filter_parts)
    cmd.extend(["-filter_complex", filter_complex, "-map", "[outv]"])
    if valid_audio:
        cmd.extend(["-map", "[outa]"])
    cmd.extend(["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p"])
    if valid_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])
    cmd.extend(["-movflags", "+faststart", str(out_mp4)])
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg concat export failed ({proc.returncode}): {proc.stderr.strip()}")
    return out_mp4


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
        render_started = time.monotonic()
        frames_seen = 0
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
                frames_seen = max(frames_seen, frame_num)
                last_progress = max(0.0, min(1.0, frame_num / float(total_frames)))
                eta = estimate_eta_sec(time.monotonic() - render_started, frames_seen, total_frames)
                if eta is not None:
                    line = f"{line} [ETA {int(round(eta))}s]"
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
        tier_name: str = "blocking",
        max_frames: int | None = None,
        resume: bool = False,
    ) -> ShotRenderResult:
        shot_dir = self.project_root / "shots" / shot.shot_id
        script_path = shot_dir / f"render_{shot.shot_id}.py"
        spec_path = shot_dir / "shot.json"
        frames_dir = shot_dir / "frames" / tier_name
        out_mp4 = shot_dir / f"proxy_{tier_name}.mp4"
        extra_args: list[str] = []
        if max_frames is not None and max_frames > 0:
            extra_args.extend(["--max-frames", str(max_frames)])
        if resume:
            extra_args.append("--resume")
        total = min(shot.duration_frames, max_frames) if (max_frames is not None and max_frames > 0) else shot.duration_frames
        return self.render_script_to_proxy(
            script_path=script_path,
            tier=tier,
            frames_dir=frames_dir,
            out_mp4=out_mp4,
            kit_root=kit_root,
            total_frames=total,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            shot_spec_path=spec_path if spec_path.exists() else None,
            extra_args=extra_args or None,
        )
