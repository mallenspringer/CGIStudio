"""Shot 04 — Stride to the Bar (96f @ 24fps, 50mm handheld tracking)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _saloon_shot_common as common


def main() -> None:
    args = common.parse_shot_args()
    shot_spec = json.loads(Path(args.shot).read_text(encoding="utf-8")) if args.shot else {"shot_id": "shot_04", "duration_frames": 96}
    tier = json.loads(Path(args.tier_config).read_text(encoding="utf-8"))
    project_root = Path(__file__).resolve().parents[2]
    kit_root = Path(args.kit)

    scene, rig, _lh, _rh = common.load_base_scene(project_root, kit_root)
    from cgi_studio_cinematography import ops as cine_ops

    # Crow strides diagonally from (-0.1, -3.1) toward bar stool area (1.15, 0.9)
    common.key_root_transform(rig, (-0.1, -3.1, 0.0), 162.0, 1)
    common.key_root_transform(rig, (0.55, -1.0, 0.0), 158.0, 48)
    common.key_root_transform(rig, (1.15, 0.9, 0.0), 120.0, 96)
    common.key_walk_cycle(rig, 1, 96, step_frames=12, amplitude=0.95)
    common.pose_bone_euler(rig, "Head", (0.0, 0.0, -14.0), 30)
    common.pose_bone_euler(rig, "Head", (0.0, 0.0, 16.0), 65)
    common.pose_bone_euler(rig, "Head", (0.0, 0.0, 0.0), 96)

    cam_cfg = shot_spec.get("camera", {})
    cam = common.create_aimed_camera(
        scene,
        "Cam_Shot04",
        location=(-2.1, -1.3, 1.48),
        target=(-0.1, -3.1, 1.25),
        lens_mm=float(cam_cfg.get("focal_length_mm", 50.0)),
        fstop=float(cam_cfg.get("fstop", 2.8)),
    )
    common.key_camera_move(cam, 1, 96, (-2.1, -1.3, 1.48), (-1.4, 2.1, 1.48), (-0.1, -3.1, 1.25), (1.15, 0.9, 1.28))
    cine_ops.add_handheld_shake(scene, cam, {"style": "handheld"})

    common.apply_shot_plugins_and_render(scene, shot_spec, tier, Path(args.frames_dir), kit_root, args.max_frames)


if __name__ == "__main__":
    main()
