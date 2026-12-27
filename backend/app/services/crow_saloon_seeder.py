"""Seeds the Vertical Slice 1 project 'crow-in-the-saloon' per dev_docs/06_VERTICAL_SLICE_CROW_SALOON.md."""

from __future__ import annotations

import shutil
from pathlib import Path

from ..contracts import (
    AssetSpec,
    CameraSpec,
    GradingSpec,
    LightingSpec,
    PluginInvocation,
    ProjectSpec,
    SceneSpec,
    ShotSpec,
    ShotSummary,
)
from .project_store import ProjectStore


PROJECT_ID = "crow-in-the-saloon"


def seed_crow_in_the_saloon(project_store: ProjectStore, repo_root: Path) -> ProjectSpec:
    """Create or refresh the 'crow-in-the-saloon' vertical slice project locally."""
    templates_dir = repo_root / "backend" / "templates" / "crow_saloon"

    try:
        project = project_store.get_project(PROJECT_ID)
    except FileNotFoundError:
        project = project_store.create_project(
            project_id=PROJECT_ID,
            title="Crow in the Saloon",
            fps=24,
            default_backend="blender",
        )

    pdir = project_store.project_dir(PROJECT_ID)

    # Ensure asset generator scripts exist in project dir
    asset_defs = [
        AssetSpec(
            id="saloon_interior",
            name="Old Western Saloon (Interior)",
            kind="set",
            script_path="assets/saloon_interior/build_saloon_interior.py",
            blend_path="assets/saloon_interior/saloon_interior.blend",
            glb_path="assets/saloon_interior/saloon_interior.glb",
            rigged=False,
        ),
        AssetSpec(
            id="cowboy_crow",
            name="Cowboy Crow",
            kind="character",
            script_path="assets/cowboy_crow/build_cowboy_crow.py",
            blend_path="assets/cowboy_crow/cowboy_crow.blend",
            glb_path="assets/cowboy_crow/cowboy_crow.glb",
            rigged=True,
        ),
    ]

    existing_assets = {a.id: a for a in project.assets}
    merged_assets: list[AssetSpec] = []
    for asset in asset_defs:
        src = templates_dir / Path(asset.script_path).name
        dst = pdir / asset.script_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
        if asset.id in existing_assets and existing_assets[asset.id].content_hash:
            asset = asset.model_copy(update={"content_hash": existing_assets[asset.id].content_hash})
        merged_assets.append(asset)
    project.assets = merged_assets
    project_store.save_project(project)

    # Scene 01
    scene_01 = SceneSpec(
        id="scene_01",
        name="Saloon Entrance",
        order=1,
        color="#d97706",
        shot_ids=["shot_01", "shot_02", "shot_03", "shot_04", "shot_05"],
    )
    project = project_store.upsert_scene(PROJECT_ID, scene_01)

    # 5 shots totaling 408 frames (17.0s @ 24fps)
    shot_defs: list[tuple[str, str, int, int, str, CameraSpec, LightingSpec, GradingSpec]] = [
        (
            "shot_01",
            "01 — Batwing Silhouette",
            1,
            96,
            "Wide establishing from mid-saloon looking toward batwing doors as Cowboy Crow silhouette pushes them open.",
            CameraSpec(focal_length_mm=28.0, fstop=4.0, use_dof=True, movement="slow_dolly_in"),
            LightingSpec(preset="western_saloon", intensity_scale=1.0, rim_boost=1.5),
            GradingSpec(view_transform="AgX", look="AgX - Medium High Contrast", exposure=0.0),
        ),
        (
            "shot_02",
            "02 — Spurred Boot Step",
            2,
            60,
            "Low-angle floor insert tracking Cowboy Crow's spurred boot planting onto sunlit dusty floorboards.",
            CameraSpec(focal_length_mm=35.0, fstop=2.2, use_dof=True, movement="lateral_track"),
            LightingSpec(preset="western_saloon", intensity_scale=1.0, rim_boost=1.3),
            GradingSpec(view_transform="AgX", look="AgX - Medium High Contrast", exposure=0.0),
        ),
        (
            "shot_03",
            "03 — Hat Brim Tilt",
            3,
            84,
            "Medium close-up hero shot; gloved hand tips cowboy hat brim upward catching warm lantern glint in eye.",
            CameraSpec(focal_length_mm=85.0, fstop=2.0, use_dof=True, movement="steadicam", focus_object_name="Crow_HeadTarget"),
            LightingSpec(preset="western_saloon", intensity_scale=1.0, rim_boost=1.4),
            GradingSpec(view_transform="AgX", look="AgX - Medium High Contrast", exposure=0.05),
        ),
        (
            "shot_04",
            "04 — Stride to the Bar",
            4,
            96,
            "Medium tracking shot along tables as Cowboy Crow strides confidently toward the mahogany bar.",
            CameraSpec(focal_length_mm=50.0, fstop=2.8, use_dof=True, movement="handheld"),
            LightingSpec(preset="western_saloon", intensity_scale=1.0, rim_boost=1.2),
            GradingSpec(view_transform="AgX", look="AgX - Medium High Contrast", exposure=0.0),
        ),
        (
            "shot_05",
            "05 — Coin on the Bar",
            5,
            72,
            "Close-up on bar counter as gloved hand sets a gleaming brass coin onto wood and taps it once.",
            CameraSpec(focal_length_mm=85.0, fstop=2.0, use_dof=True, movement="slow_dolly_in"),
            LightingSpec(preset="western_saloon", intensity_scale=1.1, rim_boost=1.1),
            GradingSpec(view_transform="AgX", look="AgX - High Contrast", exposure=0.0),
        ),
    ]

    # Copy shared shot helper once into shots/
    common_src = templates_dir / "_saloon_shot_common.py"
    common_dst = pdir / "shots" / "_saloon_shot_common.py"
    common_dst.parent.mkdir(parents=True, exist_ok=True)
    if common_src.exists():
        shutil.copy2(common_src, common_dst)

    existing_shots = {s.id: s for s in project.shots}
    for sid, name, order, frames, desc, cam, light, grade in shot_defs:
        render_src = templates_dir / f"render_{sid}.py"
        render_dst = pdir / "shots" / sid / f"render_{sid}.py"
        render_dst.parent.mkdir(parents=True, exist_ok=True)
        if render_src.exists():
            shutil.copy2(render_src, render_dst)
        prev = existing_shots.get(sid)
        summary = ShotSummary(
            id=sid,
            scene_id="scene_01",
            name=name,
            order=order,
            duration_frames=frames,
            backend="blender",
            script_path=f"shots/{sid}/render_{sid}.py",
            spec_path=f"shots/{sid}/shot.json",
            status=prev.status if prev else "pending",
            dirty=prev.dirty if prev else True,
            active_proxy_tier=prev.active_proxy_tier if prev else "blocking",
            proxy_paths=prev.proxy_paths if prev else {},
            content_hash=prev.content_hash if prev else None,
        )
        invocations = [
            PluginInvocation(
                plugin_id="cgi_studio_cinematography",
                operation_id="apply_lighting_rig",
                params=light.model_dump(),
            ),
            PluginInvocation(
                plugin_id="cgi_studio_cinematography",
                operation_id="apply_agx_grade",
                params={"look": grade.look, "exposure": grade.exposure},
            ),
        ]
        if sid in ("shot_01", "shot_02"):
            invocations.append(
                PluginInvocation(
                    plugin_id="western_dust_motes",
                    operation_id="spawn_dust_motes",
                    params={"count": 80, "emission_strength": 2.8, "seed": 42 if sid == "shot_01" else 99},
                )
            )
        spec = ShotSpec(
            shot_id=sid,
            scene_id="scene_01",
            description=desc,
            duration_frames=frames,
            fps=24,
            asset_refs=["saloon_interior", "cowboy_crow"],
            camera=cam,
            lighting=light,
            grading=grade,
            plugin_invocations=invocations,
        )
        project = project_store.upsert_shot(PROJECT_ID, summary, shot_spec=spec)

    return project
