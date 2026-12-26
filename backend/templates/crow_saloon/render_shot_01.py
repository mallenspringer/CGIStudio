"""Shot 01 — Batwing Silhouette (96f @ 24fps, 28mm wide establishing)."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _saloon_shot_common as common


def main() -> None:
    args = common.parse_shot_args()
    shot_spec = json.loads(Path(args.shot).read_text(encoding="utf-8")) if args.shot else {"shot_id": "shot_01", "duration_frames": 96}
    tier = json.loads(Path(args.tier_config).read_text(encoding="utf-8"))
    project_root = Path(__file__).resolve().parents[2]
    kit_root = Path(args.kit)

    scene, rig, left_hinge, right_hinge = common.load_base_scene(project_root, kit_root)

    # Batwing doors swing inward as crow steps through
    for hinge, angle in ((left_hinge, -72.0), (right_hinge, 72.0)):
        if hinge is None:
            continue
        hinge.rotation_euler = (0.0, 0.0, 0.0)
        hinge.keyframe_insert(data_path="rotation_euler", frame=1)
        hinge.keyframe_insert(data_path="rotation_euler", frame=18)
        hinge.rotation_euler = (0.0, 0.0, math.radians(angle))
        hinge.keyframe_insert(data_path="rotation_euler", frame=42)
        hinge.rotation_euler = (0.0, 0.0, math.radians(angle * 0.42))
        hinge.keyframe_insert(data_path="rotation_euler", frame=72)
        hinge.rotation_euler = (0.0, 0.0, math.radians(angle * 0.55))
        hinge.keyframe_insert(data_path="rotation_euler", frame=96)

    # Crow enters from porch (-6.5) onto threshold (-4.8) facing +Y (rot_z = 180 deg)
    common.key_root_transform(rig, (0.0, -6.5, 0.0), 180.0, 1)
    common.key_root_transform(rig, (0.0, -6.2, 0.0), 180.0, 18)
    common.key_root_transform(rig, (0.0, -4.85, 0.0), 180.0, 62)
    common.key_root_transform(rig, (0.0, -4.75, 0.0), 180.0, 96)
    common.key_walk_cycle(rig, 18, 62, step_frames=11, amplitude=0.9)
    common.pose_bone_euler(rig, "Head", (4.0, 0.0, 0.0), 62)
    common.pose_bone_euler(rig, "Head", (0.0, 0.0, -10.0), 96)

    cam_cfg = shot_spec.get("camera", {})
    cam = common.create_aimed_camera(
        scene,
        "Cam_Shot01",
        location=(0.15, 1.8, 1.55),
        target=(0.0, -5.2, 1.25),
        lens_mm=float(cam_cfg.get("focal_length_mm", 28.0)),
        fstop=float(cam_cfg.get("fstop", 4.0)),
    )
    common.key_camera_move(cam, 1, 96, (0.15, 1.8, 1.55), (0.05, 0.2, 1.48), (0.0, -5.2, 1.25), (0.0, -4.9, 1.32))

    common.apply_shot_plugins_and_render(scene, shot_spec, tier, Path(args.frames_dir), kit_root, args.max_frames)


if __name__ == "__main__":
    main()
