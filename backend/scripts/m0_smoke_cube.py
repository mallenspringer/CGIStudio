"""M0 headless Blender 5.2+ smoke render: rotating cube with cgi_studio_cinematography."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    script_args = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--tier-config", required=True)
    parser.add_argument("--frames-dir", required=True)
    parser.add_argument("--kit", required=True)
    parser.add_argument("--frames", type=int, default=12)
    return parser.parse_args(script_args)


def _create_cube_object(name: str, size: float = 1.6) -> bpy.types.Object:
    h = size * 0.5
    verts = [
        (-h, -h, -h),
        (h, -h, -h),
        (h, h, -h),
        (-h, h, -h),
        (-h, -h, h),
        (h, -h, h),
        (h, h, h),
        (-h, h, h),
    ]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    mat = bpy.data.materials.new(name=f"{name}_Mat")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (0.78, 0.44, 0.18, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.38
    mesh.materials.append(mat)

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _aim_object_at(obj: bpy.types.Object, target: tuple[float, float, float]) -> None:
    from mathutils import Vector

    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def main() -> None:
    args = _parse_args()
    tier = json.loads(Path(args.tier_config).read_text(encoding="utf-8"))
    frames_dir = Path(args.frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    addons_dir = str(Path(args.kit) / "blender_addons")
    if addons_dir not in sys.path:
        sys.path.insert(0, addons_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # World dark ambient backdrop so lighting rig reads clearly
    world = bpy.data.worlds.new("M0_World")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (0.04, 0.05, 0.07, 1.0)
        bg.inputs["Strength"].default_value = 0.4
    scene.world = world

    # Cube rotating 360 degrees over frame range
    cube = _create_cube_object("M0_ProofCube", size=1.6)
    scene.frame_start = 1
    scene.frame_end = args.frames
    scene.render.fps = int(tier.get("fps", 24))

    cube.rotation_euler = (0.25, 0.0, 0.0)
    cube.keyframe_insert(data_path="rotation_euler", frame=1)
    cube.rotation_euler = (0.25, 0.0, math.tau)
    cube.keyframe_insert(data_path="rotation_euler", frame=args.frames + 1)

    # Camera
    cam_data = bpy.data.cameras.new("M0_CameraData")
    cam_data.lens = 50.0
    cam_obj = bpy.data.objects.new("M0_Camera", cam_data)
    cam_obj.location = (0.0, -5.2, 2.2)
    scene.collection.objects.link(cam_obj)
    _aim_object_at(cam_obj, (0.0, 0.0, 0.0))
    scene.camera = cam_obj

    # Apply shared cgi-studio-kit plugin
    from cgi_studio_cinematography import ops as cine_ops

    cine_ops.apply_lighting_rig(scene, {"preset": "western_saloon", "intensity_scale": 1.0, "rim_boost": 1.2})
    cine_ops.apply_agx_grade(scene, {"look": "AgX - Medium High Contrast", "exposure": 0.0})

    # Configure render tier
    engine = str(tier.get("engine", "BLENDER_EEVEE"))
    try:
        scene.render.engine = engine
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"

    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = int(tier.get("samples", 16))

    scene.render.resolution_x = int(tier.get("width", 960))
    scene.render.resolution_y = int(tier.get("height", 540))
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(frames_dir / "frame_")
    scene.render.use_file_extension = True

    bpy.ops.render.render(animation=True)
    print(f"M0_SMOKE_RENDER_DONE frames={args.frames} out={frames_dir}")


if __name__ == "__main__":
    main()
