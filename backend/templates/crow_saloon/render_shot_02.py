"""Shot 02 — Spurred Boot Step (60f @ 24fps, 35mm low-angle insert)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _saloon_shot_common as common


def main() -> None:
    args = common.parse_shot_args()
    shot_spec = json.loads(Path(args.shot).read_text(encoding="utf-8")) if args.shot else {"shot_id": "shot_02", "duration_frames": 60}
    tier = json.loads(Path(args.tier_config).read_text(encoding="utf-8"))
    project_root = Path(__file__).resolve().parents[2]
    kit_root = Path(args.kit)

    scene, rig, _lh, _rh = common.load_base_scene(project_root, kit_root)

    common.key_root_transform(rig, (0.0, -5.1, 0.0), 180.0, 1)
    common.key_root_transform(rig, (0.0, -3.7, 0.0), 180.0, 60)
    common.key_walk_cycle(rig, 1, 60, step_frames=14, amplitude=1.05)

    cam_cfg = shot_spec.get("camera", {})
    cam = common.create_aimed_camera(
        scene,
        "Cam_Shot02",
        location=(-0.95, -4.3, 0.24),
        target=(0.0, -4.4, 0.14),
        lens_mm=float(cam_cfg.get("focal_length_mm", 35.0)),
        fstop=float(cam_cfg.get("fstop", 2.2)),
    )
    common.key_camera_move(cam, 1, 60, (-0.95, -4.3, 0.24), (-0.85, -3.2, 0.22), (0.0, -4.7, 0.12), (0.0, -3.6, 0.14))

    common.apply_shot_plugins_and_render(scene, shot_spec, tier, Path(args.frames_dir), kit_root, args.max_frames)


if __name__ == "__main__":
    main()
