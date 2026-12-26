"""Shot 03 — Hat Brim Tilt (84f @ 24fps, 85mm hero MCU with steadicam motion)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _saloon_shot_common as common


def main() -> None:
    args = common.parse_shot_args()
    shot_spec = json.loads(Path(args.shot).read_text(encoding="utf-8")) if args.shot else {"shot_id": "shot_03", "duration_frames": 84}
    tier = json.loads(Path(args.tier_config).read_text(encoding="utf-8"))
    project_root = Path(__file__).resolve().parents[2]
    kit_root = Path(args.kit)

    scene, rig, _lh, _rh = common.load_base_scene(project_root, kit_root)
    from cgi_studio_cinematography import ops as cine_ops

    # Crow stands inside doorway catching warm lantern glint
    common.key_root_transform(rig, (0.0, -3.2, 0.0), 172.0, 1)
    common.key_root_transform(rig, (0.0, -3.2, 0.0), 165.0, 84)

    # Right arm raises to tip hat brim upward
    common.pose_bone_euler(rig, "UpperArm_R", (0.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "Forearm_R", (0.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "UpperArm_R", (-110.0, 18.0, -14.0), 28)
    common.pose_bone_euler(rig, "Forearm_R", (-55.0, 0.0, 22.0), 28)
    common.pose_bone_euler(rig, "UpperArm_R", (-118.0, 14.0, -12.0), 50)
    common.pose_bone_euler(rig, "UpperArm_R", (-20.0, 0.0, 0.0), 84)
    common.pose_bone_euler(rig, "Forearm_R", (-12.0, 0.0, 0.0), 84)

    common.pose_bone_euler(rig, "Hat_Ctrl", (8.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "Hat_Ctrl", (8.0, 0.0, 0.0), 26)
    common.pose_bone_euler(rig, "Hat_Ctrl", (-14.0, 4.0, 0.0), 52)
    common.pose_bone_euler(rig, "Hat_Ctrl", (-10.0, 2.0, 0.0), 84)

    common.pose_bone_euler(rig, "Head", (6.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "Head", (-4.0, 0.0, -18.0), 58)
    common.pose_bone_euler(rig, "Head", (-2.0, 0.0, -22.0), 84)

    cam_cfg = shot_spec.get("camera", {})
    cam = common.create_aimed_camera(
        scene,
        "Cam_Shot03",
        location=(0.55, -1.1, 1.68),
        target=(0.0, -3.2, 1.66),
        lens_mm=float(cam_cfg.get("focal_length_mm", 85.0)),
        fstop=float(cam_cfg.get("fstop", 2.0)),
    )
    common.key_camera_move(cam, 1, 84, (0.55, -1.1, 1.68), (0.42, -1.45, 1.67), (0.0, -3.2, 1.66), (0.0, -3.2, 1.68))
    cine_ops.add_handheld_shake(scene, cam, {"style": "steadicam"})

    common.apply_shot_plugins_and_render(scene, shot_spec, tier, Path(args.frames_dir), kit_root, args.max_frames)


if __name__ == "__main__":
    main()
