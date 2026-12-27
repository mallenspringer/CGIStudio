"""Annotation persistence, frame extraction, Pillow stroke compositing, and agy prompt building."""

from __future__ import annotations

import base64
import math
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from typing import Any

from PIL import Image, ImageDraw

from ..contracts import (
    AnnotationPacket,
    DrawnStroke,
    PluginManifest,
    ProjectSpec,
    SelectedPluginRef,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def composite_strokes_on_image(
    clean_png_path: Path,
    out_png_path: Path,
    strokes: list[DrawnStroke],
) -> Path:
    """Composite normalized [0..1] director strokes onto clean_png_path and save to out_png_path."""
    with Image.open(clean_png_path) as base_img:
        canvas = base_img.convert("RGBA")
        w, h = canvas.size
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        for stroke in strokes:
            pts = [(x * w, y * h) for x, y in stroke.points]
            if not pts:
                continue
            width = max(1, int(round(stroke.width)))
            color = stroke.color

            if stroke.tool == "pen":
                if len(pts) == 1:
                    x, y = pts[0]
                    r = max(2, width)
                    draw.ellipse((x - r, y - r, x + r, y + r), fill=color)
                else:
                    draw.line(pts, fill=color, width=width, joint="curve")
            elif stroke.tool == "arrow":
                start = pts[0]
                end = pts[-1]
                draw.line([start, end], fill=color, width=width)
                dx = end[0] - start[0]
                dy = end[1] - start[1]
                angle = math.atan2(dy, dx) if (dx or dy) else 0.0
                head_len = max(12.0, width * 4.0)
                left = (
                    end[0] - head_len * math.cos(angle - math.pi / 6.0),
                    end[1] - head_len * math.sin(angle - math.pi / 6.0),
                )
                right = (
                    end[0] - head_len * math.cos(angle + math.pi / 6.0),
                    end[1] - head_len * math.sin(angle + math.pi / 6.0),
                )
                draw.polygon([end, left, right], fill=color)
            elif stroke.tool == "box":
                p0, p1 = pts[0], pts[-1]
                box = (min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1]))
                draw.rectangle(box, outline=color, width=width)
            elif stroke.tool == "circle":
                p0, p1 = pts[0], pts[-1]
                box = (min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1]))
                draw.ellipse(box, outline=color, width=width)

        merged = Image.alpha_composite(canvas, overlay).convert("RGB")
        out_png_path.parent.mkdir(parents=True, exist_ok=True)
        merged.save(out_png_path, format="PNG")
    return out_png_path


def _decode_png_data_url(data_url: str) -> bytes:
    raw = data_url.strip()
    if "," in raw and raw.startswith("data:"):
        _, raw = raw.split(",", 1)
    return base64.b64decode(raw)


def extract_shot_frame(
    project_dir: Path,
    shot_id: str,
    frame_in_shot: int,
    tier_name: str,
    fps: int,
    out_png: Path,
    ffmpeg_exe: str = "ffmpeg",
    fallback_data_url: str | None = None,
) -> Path:
    """Extract an exact shot frame preferring lossless PNG frames, then ffmpeg proxy seek, then snapshot."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = project_dir / "shots" / shot_id / "frames" / tier_name
    if frames_dir.exists():
        exact = frames_dir / f"frame_{frame_in_shot + 1:04d}.png"
        if exact.exists():
            shutil.copy2(exact, out_png)
            return out_png
        pngs = sorted(frames_dir.glob("frame_*.png"))
        if pngs:
            clamped_idx = max(0, min(len(pngs) - 1, frame_in_shot))
            shutil.copy2(pngs[clamped_idx], out_png)
            return out_png

    proxy_mp4 = project_dir / "shots" / shot_id / f"proxy_{tier_name}.mp4"
    if not proxy_mp4.exists():
        alt = sorted((project_dir / "shots" / shot_id).glob("proxy_*.mp4"))
        if alt:
            proxy_mp4 = alt[0]

    if proxy_mp4.exists():
        sec = max(0.0, frame_in_shot / float(max(1, fps)))
        cmd = [
            ffmpeg_exe,
            "-y",
            "-ss",
            f"{sec:.4f}",
            "-i",
            str(proxy_mp4),
            "-frames:v",
            "1",
            str(out_png),
        ]
        proc = subprocess.run(cmd, shell=False, capture_output=True, text=True)
        if proc.returncode == 0 and out_png.exists():
            return out_png

    if fallback_data_url:
        out_png.write_bytes(_decode_png_data_url(fallback_data_url))
        return out_png

    raise FileNotFoundError(
        f"No rendered PNG frame, proxy MP4, or snapshot available for shot '{shot_id}'."
    )


def save_shot_annotation(
    project_dir: Path,
    project_id: str,
    scene_id: str | None,
    shot_id: str,
    frame_in_shot: int,
    timecode_in_shot_sec: float,
    global_timecode_sec: float,
    instruction_text: str,
    strokes: list[DrawnStroke],
    selected_plugins: list[SelectedPluginRef],
    author_plugin_request: bool = False,
    requested_render_tier: str = "blocking",
    fps: int = 24,
    ffmpeg_exe: str = "ffmpeg",
    snapshot_data_url: str | None = None,
    voice_transcript: str | None = None,
    voice_source_path: Path | None = None,
    audio_beat_context: dict[str, Any] | None = None,
) -> AnnotationPacket:
    ann_id = f"ann_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    ann_dir = project_dir / "annotations" / ann_id
    ann_dir.mkdir(parents=True, exist_ok=True)

    if voice_source_path is not None and voice_source_path.exists():
        ext = voice_source_path.suffix.lower() or ".webm"
        dst_ext = ".wav" if ext == ".wav" else ".webm"
        shutil.copy2(voice_source_path, ann_dir / f"voice{dst_ext}")

    clean_path = ann_dir / "clean_frame.png"
    annotated_path = ann_dir / "annotated_frame.png"
    extract_shot_frame(
        project_dir=project_dir,
        shot_id=shot_id,
        frame_in_shot=frame_in_shot,
        tier_name=requested_render_tier,
        fps=fps,
        out_png=clean_path,
        ffmpeg_exe=ffmpeg_exe,
        fallback_data_url=snapshot_data_url,
    )
    composite_strokes_on_image(clean_path, annotated_path, strokes)

    packet = AnnotationPacket(
        annotation_id=ann_id,
        project_id=project_id,
        target_kind="shot",
        scene_id=scene_id,
        shot_id=shot_id,
        frame_in_shot=frame_in_shot,
        timecode_in_shot_sec=timecode_in_shot_sec,
        global_timecode_sec=global_timecode_sec,
        instruction_text=instruction_text,
        voice_transcript=voice_transcript,
        drawn_strokes_json=strokes,
        clean_frame_path=f"annotations/{ann_id}/clean_frame.png",
        annotated_frame_path=f"annotations/{ann_id}/annotated_frame.png",
        selected_plugins=selected_plugins,
        author_plugin_request=author_plugin_request,
        audio_beat_context=audio_beat_context,
        requested_render_tier=requested_render_tier,
        created_at_utc=_utc_now_iso(),
    )
    (ann_dir / "packet.json").write_text(packet.model_dump_json(indent=2), encoding="utf-8")
    return packet


def save_asset_snapshot_annotation(
    project_dir: Path,
    project_id: str,
    asset_id: str,
    instruction_text: str,
    snapshot_data_url: str,
    strokes: list[DrawnStroke],
    selected_plugins: list[SelectedPluginRef],
    author_plugin_request: bool = False,
) -> AnnotationPacket:
    ann_id = f"ann_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    ann_dir = project_dir / "annotations" / ann_id
    ann_dir.mkdir(parents=True, exist_ok=True)

    clean_path = ann_dir / "clean_frame.png"
    annotated_path = ann_dir / "annotated_frame.png"
    clean_path.write_bytes(_decode_png_data_url(snapshot_data_url))
    composite_strokes_on_image(clean_path, annotated_path, strokes)

    packet = AnnotationPacket(
        annotation_id=ann_id,
        project_id=project_id,
        target_kind="asset",
        asset_id=asset_id,
        instruction_text=instruction_text,
        drawn_strokes_json=strokes,
        clean_frame_path=f"annotations/{ann_id}/clean_frame.png",
        annotated_frame_path=f"annotations/{ann_id}/annotated_frame.png",
        selected_plugins=selected_plugins,
        author_plugin_request=author_plugin_request,
        created_at_utc=_utc_now_iso(),
    )
    (ann_dir / "packet.json").write_text(packet.model_dump_json(indent=2), encoding="utf-8")
    return packet


def build_director_annotation_prompt(
    packet: AnnotationPacket,
    project_dir: Path,
    kit_root: Path,
    plugins: list[PluginManifest],
    project: ProjectSpec | None = None,
) -> str:
    """Build a focused prompt instructing agy CLI to execute a queued director annotation."""
    plugin_map = {p.id: p for p in plugins}
    plugin_lines: list[str] = []
    for ref in packet.selected_plugins:
        manifest = plugin_map.get(ref.plugin_id)
        if manifest is None:
            plugin_lines.append(f"- {ref.plugin_id} (not found in catalog)")
            continue
        subdir = "blender_addons" if manifest.engine == "blender" else "godot_plugins"
        api_doc = kit_root / subdir / manifest.id / "AGENT_API.md"
        manifest_file = kit_root / subdir / manifest.id / "manifest.json"
        op_hint = f" (operation: {ref.operation_id})" if ref.operation_id else ""
        plugin_lines.append(f"- {manifest.id}{op_hint}: AGENT_API={api_doc} | manifest={manifest_file}")

    target_section = ""
    if packet.target_kind == "shot" and packet.shot_id:
        shot_dir = project_dir / "shots" / packet.shot_id
        target_section = (
            f"Target shot: {packet.shot_id} (frame {packet.frame_in_shot}, "
            f"{packet.timecode_in_shot_sec:.2f}s into shot)\n"
            f"- Shot spec: {shot_dir / 'shot.json'}\n"
            f"- Shot script: {shot_dir / f'render_{packet.shot_id}.py'}\n"
        )
    elif packet.asset_id:
        asset_dir = project_dir / "assets" / packet.asset_id
        target_section = (
            f"Target asset: {packet.asset_id}\n"
            f"- Asset script: {asset_dir / f'build_{packet.asset_id}.py'}\n"
        )

    skill_note = (
        "Follow the `cgi-direct` and `cgi-route-engine` skills. "
        f"Consult the living workflow doc at {kit_root / 'reference' / 'engines' / 'blender-vs-godot-workflow.md'} "
        "to decide automatically from context whether this note belongs in Blender, Godot, both (hybrid), "
        "or the CGIStudio NLE/editorial layer (cuts, trims, transitions in project.json)."
    )
    if packet.author_plugin_request:
        skill_note += (
            " The director also requested authoring or revising a reusable plugin: "
            "follow `cgi-author-plugin` first inside "
            f"{kit_root / 'blender_addons'} (or `godot_plugins`) and smoke-test it headlessly before wiring it."
        )

    plugins_block = "\n".join(plugin_lines) if plugin_lines else "- (none explicitly selected)"
    packet_file = project_dir / "annotations" / packet.annotation_id / "packet.json"
    annotated_img = project_dir / (packet.annotated_frame_path or "")
    clean_img = project_dir / (packet.clean_frame_path or "")

    editorial_block = ""
    if project is not None and packet.target_kind == "shot" and packet.shot_id:
        ordered = sorted(project.shots, key=lambda s: (s.order, s.id))
        idx = next((i for i, s in enumerate(ordered) if s.id == packet.shot_id), -1)
        prev_id = ordered[idx - 1].id if idx > 0 else None
        next_id = ordered[idx + 1].id if 0 <= idx < len(ordered) - 1 else None
        adj_trans = [
            f"{t.id}: {t.from_shot_id} -> {t.to_shot_id} ({t.kind}, {t.duration_frames}f)"
            for t in project.transitions
            if t.from_shot_id == packet.shot_id or t.to_shot_id == packet.shot_id
        ]
        editorial_block = (
            "Timeline & Transition Context (no transition selection required — infer from director note):\n"
            f"- Project JSON: {project_dir / 'project.json'} (fps={project.fps})\n"
            f"- Adjacent shots: prev={prev_id or 'none'} | next={next_id or 'none'}\n"
            f"- Nearby transitions: {'; '.join(adj_trans) if adj_trans else 'none'}\n\n"
        )

    voice_block = ""
    if packet.voice_transcript and packet.voice_transcript.strip():
        voice_block = f"Voice transcript:\n{packet.voice_transcript.strip()}\n\n"

    audio_block = ""
    if packet.audio_beat_context:
        ctx = packet.audio_beat_context
        beat_frames = [
            f"{b['frame_in_shot']}{'*' if b.get('is_downbeat') else ''}"
            for b in ctx.get("beats_in_shot", [])
        ]
        audio_block = (
            "Audio & Beat-Sync Context:\n"
            f"- Track: {ctx.get('track_name')} (BPM: {ctx.get('bpm')})\n"
            f"- Analysis JSON: {project_dir / str(ctx.get('analysis_path', ''))}\n"
            f"- Nearest beat frame in shot: {ctx.get('nearest_beat_frame_in_shot')} "
            f"(delta {ctx.get('distance_to_nearest_beat_sec')}s)\n"
            f"- Beat frames in shot (* = downbeat): {', '.join(beat_frames) or 'none'}\n\n"
        )

    return (
        f"{skill_note}\n\n"
        f"Execute director annotation `{packet.annotation_id}` for project `{packet.project_id}`.\n"
        f"{target_section}"
        f"- Packet JSON: {packet_file}\n"
        f"- Annotated frame (drawn strokes): {annotated_img}\n"
        f"- Clean reference frame: {clean_img}\n\n"
        f"Selected CGI Studio Kit plugins:\n{plugins_block}\n\n"
        f"{editorial_block}"
        f"{voice_block}"
        f"{audio_block}"
        f"Director instruction:\n{packet.instruction_text or '(see drawn strokes in annotated frame)'}\n\n"
        "Important: Make minimal, deterministic edits to the spec/script files. "
        "Do NOT run a full blocking video render yourself — CGIStudio automatically queues "
        "the proxy re-render immediately after your turn finishes."
    )
