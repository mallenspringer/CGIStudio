"""Annotation persistence and resolution-independent Pillow stroke compositing."""

from __future__ import annotations

import base64
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw

from ..contracts import AnnotationPacket, DrawnStroke, SelectedPluginRef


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
