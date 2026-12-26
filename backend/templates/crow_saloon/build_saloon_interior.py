"""Deterministic Blender 5.2+ builder for the Old Western Saloon interior set.

Headless-safe (zero VIEW_3D context overrides). Saves <out-blend> and exports <out-glb>.
Named hinge empties 'Door_Left_Hinge' and 'Door_Right_Hinge' drive the swinging batwing doors.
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


def _ensure_collection(scene: bpy.types.Scene, name: str) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        scene.collection.children.link(col)
    return col


def _make_material(
    name: str,
    base_color: tuple[float, float, float],
    roughness: float = 0.65,
    metallic: float = 0.0,
    emission_color: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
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
        if emission_color is not None and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*emission_color, 1.0)
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def _add_box(
    col: bpy.types.Collection,
    name: str,
    size: tuple[float, float, float],
    location: tuple[float, float, float],
    mat: bpy.types.Material,
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    parent: bpy.types.Object | None = None,
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((size[0], size[1], size[2], 1.0)))
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    obj.rotation_euler = tuple(math.radians(a) for a in rotation_deg)
    col.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def _add_cylinder(
    col: bpy.types.Collection,
    name: str,
    radius: float,
    depth: float,
    location: tuple[float, float, float],
    mat: bpy.types.Material,
    segments: int = 16,
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    parent: bpy.types.Object | None = None,
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segments,
        radius1=radius,
        radius2=radius,
        depth=depth,
    )
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    obj.rotation_euler = tuple(math.radians(a) for a in rotation_deg)
    col.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def _add_empty(
    col: bpy.types.Collection,
    name: str,
    location: tuple[float, float, float],
) -> bpy.types.Object:
    empty = bpy.data.objects.new(name, None)
    empty.empty_display_type = "PLAIN_AXES"
    empty.empty_display_size = 0.25
    empty.location = location
    col.objects.link(empty)
    return empty


def build_saloon(scene: bpy.types.Scene) -> int:
    col_arch = _ensure_collection(scene, "Saloon_Architecture")
    col_doors = _ensure_collection(scene, "Saloon_Doors")
    col_bar = _ensure_collection(scene, "Saloon_Bar")
    col_furn = _ensure_collection(scene, "Saloon_Furniture")
    col_light = _ensure_collection(scene, "Saloon_Lanterns")

    mat_floor_a = _make_material("Wood_Floor_A", (0.24, 0.14, 0.07), roughness=0.72)
    mat_floor_b = _make_material("Wood_Floor_B", (0.20, 0.11, 0.055), roughness=0.78)
    mat_wall = _make_material("Wood_Wall", (0.19, 0.11, 0.06), roughness=0.82)
    mat_beam = _make_material("Wood_Beam", (0.12, 0.07, 0.035), roughness=0.85)
    mat_mahogany = _make_material("Wood_Mahogany", (0.26, 0.09, 0.045), roughness=0.36)
    mat_door = _make_material("Wood_Batwing", (0.31, 0.16, 0.075), roughness=0.62)
    mat_brass = _make_material("Metal_Brass", (0.78, 0.56, 0.18), roughness=0.28, metallic=0.92)
    mat_iron = _make_material("Metal_Iron", (0.08, 0.08, 0.09), roughness=0.45, metallic=0.85)
    mat_bottle_amber = _make_material("Glass_Amber", (0.58, 0.28, 0.06), roughness=0.14)
    mat_bottle_green = _make_material("Glass_Green", (0.14, 0.36, 0.14), roughness=0.14)
    mat_mirror = _make_material("BackBar_Mirror", (0.72, 0.70, 0.65), roughness=0.08, metallic=0.95)
    mat_flame = _make_material(
        "Lantern_Flame",
        (1.0, 0.72, 0.28),
        roughness=0.2,
        emission_color=(1.0, 0.65, 0.22),
        emission_strength=14.0,
    )
    mat_porch = _make_material(
        "Exterior_Daylight_Porch",
        (0.95, 0.90, 0.78),
        roughness=0.9,
        emission_color=(0.95, 0.88, 0.72),
        emission_strength=4.5,
    )
    mat_poster = _make_material("Wanted_Poster", (0.78, 0.69, 0.52), roughness=0.92)

    # 1. Planked wooden floor (X: -4..+4, Y: -6..+6, top at Z=0)
    plank_width = 0.40
    for i in range(20):
        px = -3.8 + i * plank_width
        mat = mat_floor_a if i % 2 == 0 else mat_floor_b
        _add_box(col_arch, f"Floor_Plank_{i:02d}", (plank_width - 0.012, 12.0, 0.08), (px, 0.0, -0.04), mat)

    # Raised porch threshold + exterior backdrop
    _add_box(col_arch, "Door_Threshold", (1.9, 0.35, 0.03), (0.0, -5.5, 0.015), mat_beam)
    _add_box(col_arch, "Exterior_Porch_Floor", (8.6, 2.2, 0.08), (0.0, -7.1, -0.05), mat_floor_a)
    _add_box(col_arch, "Exterior_Sky_Portal", (8.0, 0.08, 4.4), (0.0, -8.1, 2.1), mat_porch)

    # 2. Walls (back, left, right, front doorway split) & ceiling rafters
    _add_box(col_arch, "Wall_Back", (8.2, 0.18, 3.8), (0.0, 6.0, 1.9), mat_wall)
    _add_box(col_arch, "Wall_Left", (0.18, 12.2, 3.8), (-4.0, 0.0, 1.9), mat_wall)
    _add_box(col_arch, "Wall_Right", (0.18, 12.2, 3.8), (4.0, 0.0, 1.9), mat_wall)
    _add_box(col_arch, "Wall_Front_Left", (3.22, 0.20, 3.8), (-2.39, -5.5, 1.9), mat_wall)
    _add_box(col_arch, "Wall_Front_Right", (3.22, 0.20, 3.8), (2.39, -5.5, 1.9), mat_wall)
    _add_box(col_arch, "Wall_Front_Lintel", (1.60, 0.22, 1.45), (0.0, -5.5, 3.075), mat_beam)
    _add_box(col_arch, "Door_Frame_L", (0.12, 0.26, 2.40), (-0.80, -5.5, 1.20), mat_beam)
    _add_box(col_arch, "Door_Frame_R", (0.12, 0.26, 2.40), (0.80, -5.5, 1.20), mat_beam)

    # Ceiling + rafters + structural posts
    _add_box(col_arch, "Ceiling", (8.4, 12.4, 0.14), (0.0, 0.0, 3.87), mat_beam)
    for idx, ry in enumerate((-4.0, -1.5, 1.0, 3.5)):
        _add_box(col_arch, f"Rafter_{idx:02d}", (8.0, 0.20, 0.24), (0.0, ry, 3.68), mat_beam)
    for idx, (px, py) in enumerate(((-3.75, -1.5), (3.75, -1.5), (-3.75, 3.5), (3.75, 3.5))):
        _add_box(col_arch, f"Post_{idx:02d}", (0.22, 0.22, 3.8), (px, py, 1.9), mat_beam)

    # 3. Swinging Batwing Saloon Doors with explicit hinge empties
    left_hinge = _add_empty(col_doors, "Door_Left_Hinge", (-0.74, -5.5, 1.15))
    right_hinge = _add_empty(col_doors, "Door_Right_Hinge", (0.74, -5.5, 1.15))

    _add_box(col_doors, "Batwing_Left_Panel", (0.68, 0.06, 1.18), (0.35, 0.0, 0.0), mat_door, parent=left_hinge)
    _add_box(col_doors, "Batwing_Left_BrassKick", (0.68, 0.075, 0.14), (0.35, 0.0, -0.49), mat_brass, parent=left_hinge)
    _add_box(col_doors, "Batwing_Left_RailTop", (0.70, 0.08, 0.10), (0.35, 0.0, 0.56), mat_beam, parent=left_hinge)

    _add_box(col_doors, "Batwing_Right_Panel", (0.68, 0.06, 1.18), (-0.35, 0.0, 0.0), mat_door, parent=right_hinge)
    _add_box(col_doors, "Batwing_Right_BrassKick", (0.68, 0.075, 0.14), (-0.35, 0.0, -0.49), mat_brass, parent=right_hinge)
    _add_box(col_doors, "Batwing_Right_RailTop", (0.70, 0.08, 0.10), (-0.35, 0.0, 0.56), mat_beam, parent=right_hinge)

    # 4. Long Mahogany Bar Counter (+X side) with brass footrail, shelves & bottles
    _add_box(col_bar, "Bar_Counter_Body", (0.75, 5.8, 1.04), (2.25, 1.3, 0.52), mat_mahogany)
    _add_box(col_bar, "Bar_Counter_Top", (0.95, 6.0, 0.09), (2.22, 1.3, 1.08), mat_mahogany)
    _add_cylinder(
        col_bar, "Bar_Footrail", 0.035, 5.8, (1.68, 1.3, 0.18), mat_brass, rotation_deg=(90.0, 0.0, 0.0)
    )
    _add_box(col_bar, "BackBar_Cabinet", (0.45, 5.6, 1.0), (3.65, 1.3, 0.50), mat_beam)
    _add_box(col_bar, "BackBar_Mirror", (0.04, 4.6, 1.4), (3.85, 1.3, 1.95), mat_mirror)
    for si, sz in enumerate((1.35, 1.85, 2.35)):
        _add_box(col_bar, f"BackBar_Shelf_{si}", (0.28, 5.2, 0.05), (3.68, 1.3, sz), mat_mahogany)
        for bi in range(8):
            by = -0.9 + bi * 0.62
            bmat = mat_bottle_amber if (bi + si) % 2 == 0 else mat_bottle_green
            _add_cylinder(col_bar, f"Bottle_{si}_{bi}", 0.042, 0.24, (3.66, by, sz + 0.145), bmat, segments=10)

    # 3 Bar Stools
    for idx, sy in enumerate((-0.4, 1.2, 2.8)):
        _add_cylinder(col_bar, f"Stool_Seat_{idx}", 0.20, 0.06, (1.28, sy, 0.72), mat_mahogany, segments=14)
        for leg_i in range(4):
            ang = math.radians(45 + leg_i * 90)
            lx = 1.28 + math.cos(ang) * 0.13
            ly = sy + math.sin(ang) * 0.13
            _add_cylinder(col_bar, f"Stool_Leg_{idx}_{leg_i}", 0.022, 0.70, (lx, ly, 0.35), mat_beam, segments=8)

    # 5. Four Round Tables + Chairs along -X / center-left
    table_coords = ((-2.0, -2.5), (-2.0, 0.5), (-2.0, 3.2), (-0.4, 4.1))
    for ti, (tx, ty) in enumerate(table_coords):
        _add_cylinder(col_furn, f"Table_Top_{ti}", 0.62, 0.06, (tx, ty, 0.76), mat_door, segments=18)
        _add_cylinder(col_furn, f"Table_Stem_{ti}", 0.06, 0.70, (tx, ty, 0.38), mat_beam, segments=10)
        _add_cylinder(col_furn, f"Table_Base_{ti}", 0.34, 0.05, (tx, ty, 0.025), mat_beam, segments=12)
        for ci, (dx, dy, yaw) in enumerate(((0.85, 0.0, 180.0), (-0.85, 0.0, 0.0))):
            cx, cy = tx + dx, ty + dy
            _add_box(col_furn, f"Chair_Seat_{ti}_{ci}", (0.42, 0.42, 0.05), (cx, cy, 0.46), mat_floor_a)
            _add_box(
                col_furn, f"Chair_Back_{ti}_{ci}", (0.05, 0.42, 0.46),
                (cx + (-0.18 if dx < 0 else 0.18), cy, 0.70), mat_beam, rotation_deg=(0.0, 0.0, yaw)
            )
            for li, (ox, oy) in enumerate(((-0.17, -0.17), (0.17, -0.17), (-0.17, 0.17), (0.17, 0.17))):
                _add_box(col_furn, f"Chair_Leg_{ti}_{ci}_{li}", (0.04, 0.04, 0.45), (cx + ox, cy + oy, 0.225), mat_beam)

    # 6. Hanging Oil Lanterns
    for idx, (lx, ly, lz) in enumerate(((2.1, 1.3, 2.55), (-1.9, -0.9, 2.65), (-0.3, 2.6, 2.60))):
        _add_cylinder(col_light, f"Lantern_Chain_{idx}", 0.015, 3.8 - lz, (lx, ly, (3.8 + lz) * 0.5), mat_iron, segments=8)
        _add_cylinder(col_light, f"Lantern_Cap_{idx}", 0.18, 0.08, (lx, ly, lz + 0.16), mat_iron, segments=12)
        _add_cylinder(col_light, f"Lantern_Glass_{idx}", 0.11, 0.24, (lx, ly, lz), mat_flame, segments=12)
        _add_cylinder(col_light, f"Lantern_Base_{idx}", 0.14, 0.07, (lx, ly, lz - 0.15), mat_brass, segments=12)

    # Wanted poster prop on back wall
    _add_box(col_furn, "Wanted_Poster", (0.48, 0.02, 0.62), (-1.8, 5.89, 1.85), mat_poster)

    return sum(1 for o in bpy.data.objects if o.type == "MESH")


def main() -> None:
    args = _parse_args()
    addons_dir = str(Path(args.kit) / "blender_addons")
    if addons_dir not in sys.path:
        sys.path.insert(0, addons_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    mesh_count = build_saloon(scene)

    from cgi_studio_cinematography import ops as cine_ops

    cine_ops.apply_lighting_rig(scene, {"preset": "western_saloon", "intensity_scale": 1.0, "rim_boost": 1.3})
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
        export_materials="EXPORT",
    )
    print(f"ASSET_BUILD_OK asset=saloon_interior meshes={mesh_count} glb_bytes={out_glb.stat().st_size}")


if __name__ == "__main__":
    main()
