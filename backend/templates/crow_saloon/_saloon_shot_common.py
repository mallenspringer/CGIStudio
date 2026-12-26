"""Shared headless-safe helpers for the 5 'Crow in the Saloon' Blender 5.2+ shot scripts."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector


def parse_shot_args() -> argparse.Namespace:
    argv = sys.argv
    script_args = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--shot", required=False)
    parser.add_argument("--tier-config", required=True)
    parser.add_argument("--frames-dir", required=True)
    parser.add_argument("--kit", required=True)
    parser.add_argument("--max-frames", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args(script_args)


def _append_all_objects(blend_path: Path, scene: bpy.types.Scene) -> None:
    if not blend_path.exists():
        raise FileNotFoundError(f"Required asset blend file not found: {blend_path}")
    with bpy.data.libraries.load(str(blend_path), link=False) as (data_from, data_to):
        data_to.objects = list(data_from.objects)
    for obj in data_to.objects:
        if obj is not None and obj.name not in scene.collection.objects:
            scene.collection.objects.link(obj)


def load_base_scene(
    project_root: Path,
    kit_root: Path,
) -> tuple[bpy.types.Scene, bpy.types.Object | None, bpy.types.Object | None, bpy.types.Object | None]:
    addons_dir = str(kit_root / "blender_addons")
    if addons_dir not in sys.path:
        sys.path.insert(0, addons_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Dark warm-cool interior ambient world so practicals & doorway shaft dominate
    world = bpy.data.worlds.new("Saloon_World")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (0.045, 0.038, 0.032, 1.0)
        bg.inputs["Strength"].default_value = 0.32
    scene.world = world

    _append_all_objects(project_root / "assets" / "saloon_interior" / "saloon_interior.blend", scene)
    _append_all_objects(project_root / "assets" / "cowboy_crow" / "cowboy_crow.blend", scene)

    # Remove any imported cameras so each shot owns its active camera cleanly
    for obj in list(bpy.data.objects):
        if obj.type == "CAMERA":
            bpy.data.objects.remove(obj, do_unlink=True)

    rig_obj = bpy.data.objects.get("CowboyCrow_Rig")
    left_hinge = bpy.data.objects.get("Door_Left_Hinge")
    right_hinge = bpy.data.objects.get("Door_Right_Hinge")
    return scene, rig_obj, left_hinge, right_hinge


def pose_bone_euler(
    rig_obj: bpy.types.Object | None,
    bone_name: str,
    rot_deg: tuple[float, float, float],
    frame: int,
) -> None:
    if rig_obj is None or rig_obj.pose is None:
        return
    pbone = rig_obj.pose.bones.get(bone_name)
    if pbone is None:
        return
    pbone.rotation_mode = "XYZ"
    pbone.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    pbone.keyframe_insert(data_path="rotation_euler", frame=frame)


def key_walk_cycle(
    rig_obj: bpy.types.Object | None,
    start_frame: int,
    end_frame: int,
    step_frames: int = 12,
    amplitude: float = 1.0,
) -> None:
    if rig_obj is None:
        return
    phase = 0
    for f in range(start_frame, end_frame + 1, max(4, step_frames)):
        swing = 24.0 * amplitude * (1.0 if phase % 2 == 0 else -1.0)
        pose_bone_euler(rig_obj, "Thigh_L", (swing, 0.0, 0.0), f)
        pose_bone_euler(rig_obj, "Thigh_R", (-swing, 0.0, 0.0), f)
        pose_bone_euler(rig_obj, "Shin_L", (max(0.0, -swing * 0.65), 0.0, 0.0), f)
        pose_bone_euler(rig_obj, "Shin_R", (max(0.0, swing * 0.65), 0.0, 0.0), f)
        pose_bone_euler(rig_obj, "UpperArm_L", (-swing * 0.48, 0.0, 0.0), f)
        pose_bone_euler(rig_obj, "UpperArm_R", (swing * 0.48, 0.0, 0.0), f)
        pose_bone_euler(rig_obj, "Tail", (-4.0 if phase % 2 == 0 else 4.0, 0.0, 0.0), f)
        phase += 1


def key_root_transform(
    rig_obj: bpy.types.Object | None,
    location: tuple[float, float, float],
    rot_z_deg: float,
    frame: int,
) -> None:
    if rig_obj is None:
        return
    rig_obj.location = location
    rig_obj.rotation_euler = (0.0, 0.0, math.radians(rot_z_deg))
    rig_obj.keyframe_insert(data_path="location", frame=frame)
    rig_obj.keyframe_insert(data_path="rotation_euler", frame=frame)


def aim_object_at(obj: bpy.types.Object, target: tuple[float, float, float]) -> None:
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def create_aimed_camera(
    scene: bpy.types.Scene,
    name: str,
    location: tuple[float, float, float],
    target: tuple[float, float, float],
    lens_mm: float,
    fstop: float,
    use_dof: bool = True,
) -> bpy.types.Object:
    cam_data = bpy.data.cameras.new(f"{name}_Data")
    cam_data.sensor_width = 36.0
    cam_data.lens = lens_mm
    cam_data.dof.use_dof = use_dof
    cam_data.dof.aperture_fstop = fstop
    cam_data.dof.focus_distance = (Vector(target) - Vector(location)).length

    cam_obj = bpy.data.objects.new(name, cam_data)
    cam_obj.location = location
    scene.collection.objects.link(cam_obj)
    aim_object_at(cam_obj, target)
    scene.camera = cam_obj
    return cam_obj


def key_camera_move(
    cam_obj: bpy.types.Object,
    start_frame: int,
    end_frame: int,
    start_loc: tuple[float, float, float],
    end_loc: tuple[float, float, float],
    start_target: tuple[float, float, float],
    end_target: tuple[float, float, float],
) -> None:
    cam_obj.location = start_loc
    aim_object_at(cam_obj, start_target)
    cam_obj.keyframe_insert(data_path="location", frame=start_frame)
    cam_obj.keyframe_insert(data_path="rotation_euler", frame=start_frame)

    cam_obj.location = end_loc
    aim_object_at(cam_obj, end_target)
    cam_obj.keyframe_insert(data_path="location", frame=end_frame)
    cam_obj.keyframe_insert(data_path="rotation_euler", frame=end_frame)


def apply_shot_plugins_and_render(
    scene: bpy.types.Scene,
    shot_spec: dict[str, Any],
    tier: dict[str, Any],
    frames_dir: Path,
    kit_root: Path,
    max_frames: int | None = None,
) -> None:
    from cgi_studio_cinematography import ops as cine_ops

    # Apply camera spec overrides if present
    cam_cfg = shot_spec.get("camera", {})
    if scene.camera is not None and cam_cfg:
        cine_ops.configure_camera(scene, scene.camera, cam_cfg)

    # Apply lighting & grading from shot_spec
    light_cfg = shot_spec.get("lighting", {"preset": "western_saloon", "intensity_scale": 1.0, "rim_boost": 1.3})
    cine_ops.apply_lighting_rig(scene, light_cfg)

    grade_cfg = shot_spec.get("grading", {"look": "AgX - Medium High Contrast", "exposure": 0.0})
    cine_ops.apply_agx_grade(scene, grade_cfg)

    # Apply Blender 5.2 compositor preset when enabled by render tier (lookdev / final)
    if bool(tier.get("enable_compositor", False)) and hasattr(cine_ops, "apply_compositor_preset"):
        comp_preset = str(grade_cfg.get("compositor_preset", "western_master"))
        comp_res = cine_ops.apply_compositor_preset(scene, {"preset": comp_preset})
        print(f"COMPOSITOR_APPLIED preset={comp_preset} result={comp_res}")
    elif hasattr(cine_ops, "apply_compositor_preset"):
        cine_ops.apply_compositor_preset(scene, {"preset": "none"})

    # Set timeline range before running dynamic plugins so animated plugins (e.g. dust motes)
    # keyframe across the exact shot frame range.
    fps = int(tier.get("fps", shot_spec.get("fps", 24)))
    total_frames = int(shot_spec.get("duration_frames", 60))
    if max_frames is not None and max_frames > 0:
        total_frames = min(total_frames, int(max_frames))
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = total_frames

    # Dynamically dispatch any non-cinematography plugin_invocations from cgi-studio-kit
    import importlib
    import inspect

    addons_root = Path(kit_root) / "blender_addons"
    for inv in shot_spec.get("plugin_invocations", []):
        pid = str(inv.get("plugin_id", ""))
        oid = str(inv.get("operation_id", ""))
        if not pid or not oid or pid == "cgi_studio_cinematography":
            continue
        manifest_path = addons_root / pid / "manifest.json"
        if not manifest_path.exists():
            print(f"PLUGIN_SKIP missing_manifest plugin={pid}")
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        op_def = next((o for o in manifest.get("operations", []) if o.get("id") == oid), None)
        if op_def is None:
            print(f"PLUGIN_SKIP missing_op plugin={pid} op={oid}")
            continue
        mod = importlib.import_module(f"{pid}.ops")
        fn = getattr(mod, op_def["callable"])
        params = inv.get("params", {}) or {}
        sig = inspect.signature(fn)
        pos_params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(pos_params) >= 3:
            res = fn(scene, scene.camera, params)
        else:
            res = fn(scene, params)
        print(f"PLUGIN_APPLIED plugin={pid} op={oid} result={res}")

    # Render tier configuration (GTX 1660 Ti 6 GB VRAM safe)
    engine = str(tier.get("engine", "BLENDER_EEVEE"))
    try:
        scene.render.engine = engine
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"

    if engine.startswith("BLENDER_EEVEE") and hasattr(scene, "eevee"):
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = int(tier.get("samples", 16))
    elif engine == "CYCLES" and hasattr(scene, "cycles"):
        scene.cycles.device = "GPU"
        scene.cycles.samples = int(tier.get("samples", 64))
        scene.cycles.use_adaptive_sampling = True
        if tier.get("adaptive_threshold") is not None:
            scene.cycles.adaptive_threshold = float(tier["adaptive_threshold"])
        scene.cycles.use_denoising = bool(tier.get("use_denoising", True))

    scene.render.resolution_x = int(tier.get("width", 960))
    scene.render.resolution_y = int(tier.get("height", 540))
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    frames_dir.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(frames_dir / "frame_")
    scene.render.use_file_extension = True

    resume = "--resume" in sys.argv
    if resume:
        # Resumable frame sequence: skip frames whose PNG already exists and is non-empty
        scene.render.use_overwrite = False
        scene.render.use_placeholder = False
        missing = [
            f for f in range(1, total_frames + 1)
            if not (frames_dir / f"frame_{f:04d}.png").exists()
            or (frames_dir / f"frame_{f:04d}.png").stat().st_size == 0
        ]
        print(f"RESUME_CHECK total={total_frames} missing={len(missing)}")
        if not missing:
            print(f"SHOT_RENDER_DONE shot={shot_spec.get('shot_id', 'unknown')} frames={total_frames} resumed=true out={frames_dir}")
            return
    else:
        scene.render.use_overwrite = True

    bpy.ops.render.render(animation=True)
    print(f"SHOT_RENDER_DONE shot={shot_spec.get('shot_id', 'unknown')} frames={total_frames} out={frames_dir}")
