"""Shot 05 — Coin on the Bar (72f @ 24fps, 85mm close-up push-in)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _saloon_shot_common as common


def _create_brass_coin(scene: bpy.types.Scene, location: tuple[float, float, float]) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=24, radius1=0.045, radius2=0.045, depth=0.010)
    mesh = bpy.data.meshes.new("Brass_Coin_Mesh")
    bm.to_mesh(mesh)
    bm.free()

    mat = bpy.data.materials.new("Coin_GoldBrass")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (0.96, 0.72, 0.22, 1.0)
        bsdf.inputs["Metallic"].default_value = 0.98
        bsdf.inputs["Roughness"].default_value = 0.16
    mesh.materials.append(mat)

    obj = bpy.data.objects.new("Brass_Coin", mesh)
    obj.location = location
    scene.collection.objects.link(obj)
    return obj


def main() -> None:
    args = common.parse_shot_args()
    shot_spec = json.loads(Path(args.shot).read_text(encoding="utf-8")) if args.shot else {"shot_id": "shot_05", "duration_frames": 72}
    tier = json.loads(Path(args.tier_config).read_text(encoding="utf-8"))
    project_root = Path(__file__).resolve().parents[2]
    kit_root = Path(args.kit)

    scene, rig, _lh, _rh = common.load_base_scene(project_root, kit_root)

    # Crow stands beside bar counter facing +X (rot_z = 90 deg)
    common.key_root_transform(rig, (1.42, 0.9, 0.0), -90.0, 1)
    common.key_root_transform(rig, (1.42, 0.9, 0.0), -90.0, 72)

    # Hand places & taps coin on bar top (Z = 1.125)
    coin = _create_brass_coin(scene, (1.92, 0.9, 1.24))
    coin.keyframe_insert(data_path="location", frame=1)
    coin.location = (1.95, 0.9, 1.131)
    coin.keyframe_insert(data_path="location", frame=24)
    coin.location = (1.95, 0.9, 1.131)
    coin.keyframe_insert(data_path="location", frame=72)

    common.pose_bone_euler(rig, "UpperArm_R", (-52.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "Forearm_R", (-30.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "UpperArm_R", (-46.0, 0.0, 0.0), 26)
    common.pose_bone_euler(rig, "Forearm_R", (-18.0, 0.0, 0.0), 26)
    common.pose_bone_euler(rig, "UpperArm_R", (-58.0, 0.0, 0.0), 42)
    common.pose_bone_euler(rig, "UpperArm_R", (-46.0, 0.0, 0.0), 54)
    common.pose_bone_euler(rig, "Head", (12.0, 0.0, 0.0), 1)
    common.pose_bone_euler(rig, "Head", (-6.0, 0.0, 0.0), 72)

    cam_cfg = shot_spec.get("camera", {})
    cam = common.create_aimed_camera(
        scene,
        "Cam_Shot05",
        location=(1.85, -0.45, 1.38),
        target=(1.95, 0.9, 1.15),
        lens_mm=float(cam_cfg.get("focal_length_mm", 85.0)),
        fstop=float(cam_cfg.get("fstop", 2.0)),
    )
    common.key_camera_move(cam, 1, 72, (1.85, -0.45, 1.38), (1.92, 0.05, 1.30), (1.95, 0.9, 1.15), (1.95, 0.9, 1.14))

    common.apply_shot_plugins_and_render(scene, shot_spec, tier, Path(args.frames_dir), kit_root, args.max_frames)


if __name__ == "__main__":
    main()
