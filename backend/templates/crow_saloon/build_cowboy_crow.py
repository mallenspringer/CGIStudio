"""Deterministic Blender 5.2+ builder for the rigged Anthropomorphic Cowboy Crow.

Creates named Armature 'CowboyCrow_Rig' with rigid bone-weighted SkinnedMesh geometry so
all joints deform cleanly in Blender and export with GLTF skins for Three.js SkeletonHelper.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    script_args = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-blend", required=True)
    parser.add_argument("--out-glb", required=True)
    parser.add_argument("--kit", required=True)
    return parser.parse_args(script_args)


def _make_material(
    name: str,
    base_color: tuple[float, float, float],
    roughness: float = 0.65,
    metallic: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (*base_color, 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
    return mat


def _create_rig(col: bpy.types.Collection) -> bpy.types.Object:
    arm_data = bpy.data.armatures.new("CowboyCrow_Rig_Data")
    arm_obj = bpy.data.objects.new("CowboyCrow_Rig", arm_data)
    col.objects.link(arm_obj)

    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")

    eb = arm_data.edit_bones

    def add_bone(
        name: str,
        head: tuple[float, float, float],
        tail: tuple[float, float, float],
        parent_name: str | None = None,
    ) -> bpy.types.EditBone:
        b = eb.new(name)
        b.head = head
        b.tail = tail
        if parent_name:
            b.parent = eb[parent_name]
        return b

    # Core spine
    add_bone("Root", (0.0, 0.0, 0.0), (0.0, 0.0, 0.18))
    add_bone("Pelvis", (0.0, 0.0, 0.86), (0.0, 0.0, 1.02), "Root")
    add_bone("Spine", (0.0, 0.0, 1.02), (0.0, 0.0, 1.24), "Pelvis")
    add_bone("Chest", (0.0, 0.0, 1.24), (0.0, 0.0, 1.46), "Spine")
    add_bone("Neck", (0.0, 0.0, 1.46), (0.0, -0.02, 1.56), "Chest")
    add_bone("Head", (0.0, -0.02, 1.56), (0.0, -0.02, 1.76), "Neck")
    add_bone("Beak_Lower", (0.0, -0.14, 1.62), (0.0, -0.34, 1.59), "Head")
    add_bone("Hat_Ctrl", (0.0, -0.01, 1.74), (0.0, -0.01, 1.92), "Head")
    add_bone("Tail", (0.0, 0.14, 0.88), (0.0, 0.44, 0.68), "Pelvis")

    # Arms (symmetric L = +X, R = -X)
    for side, sx in (("L", 1.0), ("R", -1.0)):
        add_bone(f"Shoulder_{side}", (sx * 0.08, 0.0, 1.40), (sx * 0.22, 0.0, 1.40), "Chest")
        add_bone(f"UpperArm_{side}", (sx * 0.22, 0.0, 1.40), (sx * 0.31, 0.02, 1.12), f"Shoulder_{side}")
        add_bone(f"Forearm_{side}", (sx * 0.31, 0.02, 1.12), (sx * 0.34, -0.06, 0.86), f"UpperArm_{side}")
        add_bone(f"Hand_{side}", (sx * 0.34, -0.06, 0.86), (sx * 0.34, -0.10, 0.74), f"Forearm_{side}")

    # Legs
    for side, sx in (("L", 1.0), ("R", -1.0)):
        add_bone(f"Thigh_{side}", (sx * 0.12, 0.0, 0.86), (sx * 0.13, -0.02, 0.48), "Pelvis")
        add_bone(f"Shin_{side}", (sx * 0.13, -0.02, 0.48), (sx * 0.13, 0.03, 0.14), f"Thigh_{side}")
        add_bone(f"Foot_{side}", (sx * 0.13, 0.03, 0.14), (sx * 0.13, -0.17, 0.05), f"Shin_{side}")

    bpy.ops.object.mode_set(mode="OBJECT")
    arm_obj.select_set(False)
    return arm_obj


def _make_part_object(
    name: str,
    bm: bmesh.types.BMesh,
    mat: bpy.types.Material,
    bone_name: str,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = bpy.data.objects.new(name, mesh)
    vg = obj.vertex_groups.new(name=bone_name)
    if len(mesh.vertices) > 0:
        vg.add(list(range(len(mesh.vertices))), 1.0, "REPLACE")
    return obj


def _bm_box(size: tuple[float, float, float], pos: tuple[float, float, float], rot_x: float = 0.0) -> bmesh.types.BMesh:
    bm = bmesh.new()
    xf = Matrix.Translation(pos) @ Matrix.Rotation(math.radians(rot_x), 4, "X") @ Matrix.Diagonal((*size, 1.0))
    bmesh.ops.create_cube(bm, size=1.0, matrix=xf)
    return bm


def _bm_sphere(radius: tuple[float, float, float], pos: tuple[float, float, float], segments: int = 16) -> bmesh.types.BMesh:
    bm = bmesh.new()
    xf = Matrix.Translation(pos) @ Matrix.Diagonal((*radius, 1.0))
    bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=12, radius=1.0, matrix=xf)
    return bm


def _bm_cone(
    r1: float,
    r2: float,
    depth: float,
    pos: tuple[float, float, float],
    rot_x: float = 0.0,
    segments: int = 16,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
) -> bmesh.types.BMesh:
    bm = bmesh.new()
    xf = (
        Matrix.Translation(pos)
        @ Matrix.Rotation(math.radians(rot_x), 4, "X")
        @ Matrix.Diagonal((scale_x, scale_y, 1.0, 1.0))
    )
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=segments, radius1=r1, radius2=r2, depth=depth, matrix=xf
    )
    return bm


def build_cowboy_crow(scene: bpy.types.Scene) -> tuple[int, int]:
    col = bpy.data.collections.new("CowboyCrow")
    scene.collection.children.link(col)

    arm_obj = _create_rig(col)

    mat_feather = _make_material("Crow_Feathers", (0.045, 0.048, 0.065), roughness=0.42, metallic=0.18)
    mat_beak = _make_material("Crow_Beak", (0.07, 0.07, 0.08), roughness=0.32, metallic=0.12)
    mat_eye = _make_material("Crow_Eye_Amber", (0.95, 0.68, 0.16), roughness=0.12, metallic=0.05)
    mat_duster = _make_material("Coat_Duster_Tan", (0.48, 0.36, 0.24), roughness=0.84)
    mat_vest = _make_material("Vest_Leather", (0.14, 0.09, 0.06), roughness=0.58)
    mat_bandana = _make_material("Bandana_Crimson", (0.64, 0.09, 0.09), roughness=0.82)
    mat_hat = _make_material("Hat_Felt", (0.18, 0.11, 0.065), roughness=0.88)
    mat_brass = _make_material("Brass_Spur_Buckle", (0.85, 0.64, 0.20), roughness=0.26, metallic=0.92)
    mat_boot = _make_material("Boot_Leather", (0.16, 0.09, 0.05), roughness=0.48)
    mat_glove = _make_material("Glove_Leather", (0.12, 0.08, 0.05), roughness=0.56)

    parts: list[bpy.types.Object] = []

    def add(name: str, bm: bmesh.types.BMesh, mat: bpy.types.Material, bone: str) -> None:
        obj = _make_part_object(name, bm, mat, bone)
        col.objects.link(obj)
        parts.append(obj)

    # Head, beak & amber eyes
    add("Head_Skull", _bm_sphere((0.145, 0.165, 0.145), (0.0, -0.02, 1.65)), mat_feather, "Head")
    add("Beak_Upper", _bm_cone(0.065, 0.012, 0.24, (0.0, -0.24, 1.645), rot_x=96.0, segments=10), mat_beak, "Head")
    add("Beak_Lower_Mesh", _bm_cone(0.048, 0.010, 0.19, (0.0, -0.22, 1.60), rot_x=88.0, segments=10), mat_beak, "Beak_Lower")
    add("Eye_L", _bm_sphere((0.024, 0.024, 0.024), (0.085, -0.145, 1.68), segments=10), mat_eye, "Head")
    add("Eye_R", _bm_sphere((0.024, 0.024, 0.024), (-0.085, -0.145, 1.68), segments=10), mat_eye, "Head")

    # Wide-brim weathered cowboy hat bound to Hat_Ctrl
    add("Hat_Brim", _bm_cone(0.32, 0.30, 0.026, (0.0, -0.01, 1.755), segments=24, scale_x=0.95, scale_y=1.18), mat_hat, "Hat_Ctrl")
    add("Hat_Crown", _bm_cone(0.155, 0.125, 0.17, (0.0, -0.01, 1.845), segments=20, scale_x=0.90, scale_y=1.08), mat_hat, "Hat_Ctrl")
    add("Hat_Band", _bm_cone(0.162, 0.156, 0.032, (0.0, -0.01, 1.785), segments=20, scale_x=0.90, scale_y=1.08), mat_brass, "Hat_Ctrl")

    # Neck & crimson bandana
    add("Neck_Core", _bm_cone(0.085, 0.072, 0.16, (0.0, -0.01, 1.50)), mat_feather, "Neck")
    add("Bandana_Collar", _bm_cone(0.155, 0.115, 0.10, (0.0, -0.01, 1.46)), mat_bandana, "Chest")
    add("Bandana_FrontTip", _bm_cone(0.10, 0.01, 0.18, (0.0, -0.15, 1.37), rot_x=18.0, segments=6), mat_bandana, "Chest")

    # Torso: vest + tan duster coat + belt buckle
    add("Chest_Vest", _bm_cone(0.19, 0.21, 0.32, (0.0, 0.0, 1.30), scale_x=1.08, scale_y=0.82), mat_vest, "Chest")
    add("Duster_Back", _bm_box((0.42, 0.16, 0.48), (0.0, 0.09, 1.24)), mat_duster, "Chest")
    add("Duster_Shoulder_L", _bm_sphere((0.14, 0.16, 0.09), (0.18, 0.0, 1.42)), mat_duster, "Chest")
    add("Duster_Shoulder_R", _bm_sphere((0.14, 0.16, 0.09), (-0.18, 0.0, 1.42)), mat_duster, "Chest")
    add("Pelvis_Core", _bm_cone(0.18, 0.19, 0.22, (0.0, 0.0, 0.96), scale_x=1.05, scale_y=0.82), mat_vest, "Pelvis")
    add("Belt_Buckle", _bm_box((0.085, 0.03, 0.06), (0.0, -0.16, 0.98)), mat_brass, "Pelvis")
    add("Duster_Skirt_L", _bm_box((0.20, 0.22, 0.56), (0.14, 0.07, 0.72)), mat_duster, "Pelvis")
    add("Duster_Skirt_R", _bm_box((0.20, 0.22, 0.56), (-0.14, 0.07, 0.72)), mat_duster, "Pelvis")

    # Tail feathers
    add("Tail_Fan_Center", _bm_box((0.16, 0.34, 0.035), (0.0, 0.28, 0.78), rot_x=-28.0), mat_feather, "Tail")
    add("Tail_Fan_Left", _bm_box((0.11, 0.30, 0.030), (0.09, 0.26, 0.79), rot_x=-28.0), mat_feather, "Tail")
    add("Tail_Fan_Right", _bm_box((0.11, 0.30, 0.030), (-0.09, 0.26, 0.79), rot_x=-28.0), mat_feather, "Tail")

    # Arms & gloved hands
    for side, sx in (("L", 1.0), ("R", -1.0)):
        add(f"UpperArm_{side}_Sleeve", _bm_cone(0.068, 0.056, 0.30, (sx * 0.27, 0.01, 1.26)), mat_duster, f"UpperArm_{side}")
        add(f"Forearm_{side}_Sleeve", _bm_cone(0.056, 0.048, 0.28, (sx * 0.33, -0.02, 0.99)), mat_duster, f"Forearm_{side}")
        add(f"Hand_{side}_Glove", _bm_sphere((0.052, 0.062, 0.072), (sx * 0.34, -0.08, 0.80), segments=10), mat_glove, f"Hand_{side}")

    # Legs, leather boots & brass spurs
    for side, sx in (("L", 1.0), ("R", -1.0)):
        add(f"Thigh_{side}_Leg", _bm_cone(0.078, 0.060, 0.40, (sx * 0.125, -0.01, 0.67)), mat_vest, f"Thigh_{side}")
        add(f"Boot_Shaft_{side}", _bm_cone(0.068, 0.055, 0.34, (sx * 0.13, 0.01, 0.30)), mat_boot, f"Shin_{side}")
        add(f"Boot_Foot_{side}", _bm_box((0.11, 0.26, 0.11), (sx * 0.13, -0.07, 0.06)), mat_boot, f"Foot_{side}")
        add(f"Boot_Spur_{side}", _bm_cone(0.036, 0.036, 0.015, (sx * 0.13, 0.08, 0.09), rot_x=90.0, segments=10), mat_brass, f"Foot_{side}")

    # Join all parts into one skinned mesh so glTF exports a single clean SkinnedMesh
    bpy.ops.object.select_all(action="DESELECT")
    for obj in parts:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()

    crow_mesh = bpy.context.view_layer.objects.active
    crow_mesh.name = "CowboyCrow_Mesh"
    crow_mesh.parent = arm_obj
    mod = crow_mesh.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm_obj

    bone_count = len(arm_obj.data.bones)
    mesh_count = sum(1 for o in bpy.data.objects if o.type == "MESH")
    return bone_count, mesh_count


def main() -> None:
    args = _parse_args()
    addons_dir = str(Path(args.kit) / "blender_addons")
    if addons_dir not in sys.path:
        sys.path.insert(0, addons_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    bone_count, mesh_count = build_cowboy_crow(scene)

    from cgi_studio_cinematography import ops as cine_ops

    cine_ops.apply_lighting_rig(scene, {"preset": "three_point", "intensity_scale": 1.0, "rim_boost": 1.2})
    cine_ops.apply_agx_grade(scene, {"look": "AgX - Medium High Contrast", "exposure": 0.0})

    out_blend = Path(args.out_blend)
    out_glb = Path(args.out_glb)
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    out_glb.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))
    bpy.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_yup=True,
        export_skins=True,
        export_animations=True,
        export_materials="EXPORT",
    )
    print(
        f"ASSET_BUILD_OK asset=cowboy_crow bones={bone_count} meshes={mesh_count} glb_bytes={out_glb.stat().st_size}"
    )


if __name__ == "__main__":
    main()
