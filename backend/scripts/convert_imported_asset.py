"""Headless Blender 5.2+ importer/converter for human-created or existing 3D assets.

Supports .blend, .glb, .gltf, .obj, and .fbx. Writes both a native .blend file and
a .glb copy for CGIStudio's Three.js Model View and Godot 4.7 Movie Maker.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy


def parse_args() -> argparse.Namespace:
    argv = sys.argv
    script_args = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-file", required=True)
    parser.add_argument("--out-blend", required=True)
    parser.add_argument("--out-glb", required=True)
    return parser.parse_args(script_args)


def main() -> None:
    args = parse_args()
    in_path = Path(args.in_file).resolve()
    out_blend = Path(args.out_blend).resolve()
    out_glb = Path(args.out_glb).resolve()

    if not in_path.exists():
        raise FileNotFoundError(f"Input asset not found: {in_path}")

    out_blend.parent.mkdir(parents=True, exist_ok=True)
    out_glb.parent.mkdir(parents=True, exist_ok=True)

    ext = in_path.suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(in_path))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if ext in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=str(in_path))
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=str(in_path))
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(in_path))
        else:
            raise ValueError(f"Unsupported 3D asset extension: '{ext}'")

    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    bone_count = sum(len(a.data.bones) for a in armatures)
    rigged = len(armatures) > 0

    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))
    bpy.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_skins=True,
        export_yup=True,
        use_selection=False,
    )
    print(f"IMPORT_ASSET_OK rigged={str(rigged).lower()} meshes={len(meshes)} bones={bone_count}")


if __name__ == "__main__":
    main()
