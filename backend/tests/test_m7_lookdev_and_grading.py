"""M7 tests: content-hash caching/skip, force re-render, ETA estimator, and Blender 5.2 compositor presets."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import load_studio_config
from app.contracts import ProjectSpec, ShotSpec, ShotSummary
from app.main import create_app
from app.services.job_runner import compute_shot_input_hash
from app.workers.blender_backend import estimate_eta_sec


def test_estimate_eta_sec() -> None:
    assert estimate_eta_sec(10.0, 0, 100) is None
    assert estimate_eta_sec(10.0, 100, 100) is None
    assert estimate_eta_sec(10.0, 20, 100) == 40.0
    assert estimate_eta_sec(0.0, 10, 50) is None


def test_content_hash_determinism_and_invalidation(tmp_path: Path) -> None:
    pdir = tmp_path / "proj"
    (pdir / "shots" / "shot_01").mkdir(parents=True)
    script = pdir / "shots" / "shot_01" / "render_shot_01.py"
    script.write_text("# v1\n", encoding="utf-8")

    spec = ShotSpec(
        shot_id="shot_01",
        scene_id="scene_01",
        description="Test shot",
        duration_frames=24,
    )
    proj = ProjectSpec(
        project_id="proj",
        title="Proj",
        shots=[
            ShotSummary(
                id="shot_01",
                scene_id="scene_01",
                name="Shot 01",
                order=1,
                duration_frames=24,
                script_path="shots/shot_01/render_shot_01.py",
                spec_path="shots/shot_01/shot.json",
            )
        ],
    )
    tier = load_studio_config().render_tiers["blocking"].model_dump()

    h1 = compute_shot_input_hash(pdir, proj, spec, "blocking", tier)
    h2 = compute_shot_input_hash(pdir, proj, spec, "blocking", tier)
    assert h1 == h2 and h1.startswith("sha256:")

    # Changing grading preset invalidates hash
    spec_graded = spec.model_copy(
        update={"grading": spec.grading.model_copy(update={"compositor_preset": "noir_contrast"})}
    )
    h3 = compute_shot_input_hash(pdir, proj, spec_graded, "blocking", tier)
    assert h3 != h1

    # Changing script bytes invalidates hash
    script.write_text("# v2\n", encoding="utf-8")
    h4 = compute_shot_input_hash(pdir, proj, spec, "blocking", tier)
    assert h4 != h1


def test_grading_presets_api_updates_shot_and_marks_dirty(tmp_path: Path) -> None:
    app = create_app(projects_root=tmp_path / "projects", mock_agy=True)
    with TestClient(app) as client:
        r_presets = client.get("/api/grading/presets")
        assert r_presets.status_code == 200
        presets = r_presets.json()
        preset_ids = {p["id"] for p in presets}
        assert {"western_master", "western_warm_cool", "lantern_bloom", "noir_contrast", "clean_neutral"} <= preset_ids

        assert client.post("/api/projects", json={"project_id": "grade-proj", "title": "Grade"}).status_code == 201
        shot_summary = ShotSummary(
            id="shot_01",
            scene_id="scene_01",
            name="Shot 01",
            order=1,
            duration_frames=24,
            script_path="shots/shot_01/render_shot_01.py",
            spec_path="shots/shot_01/shot.json",
            status="ready",
            dirty=False,
        )
        shot_spec = ShotSpec(
            shot_id="shot_01",
            scene_id="scene_01",
            description="Test",
            duration_frames=24,
        )
        assert client.put(
            "/api/projects/grade-proj/shots",
            json={"shot": shot_summary.model_dump(), "shot_spec": shot_spec.model_dump()},
        ).status_code == 200

        res = client.post(
            "/api/projects/grade-proj/shots/shot_01/grading",
            json={"preset_id": "lantern_bloom"},
        )
        assert res.status_code == 200
        updated_spec = res.json()
        assert updated_spec["grading"]["look"] == "AgX - Punchy"
        assert updated_spec["grading"]["compositor_preset"] == "lantern_bloom"

        proj = client.get("/api/projects/grade-proj").json()
        s0 = proj["shots"][0]
        assert s0["dirty"] is True
        assert s0["status"] == "dirty"

        bad = client.post(
            "/api/projects/grade-proj/shots/shot_01/grading",
            json={"preset_id": "unknown_preset"},
        )
        assert bad.status_code == 400


def test_blender_compositor_presets_headless() -> None:
    cfg = load_studio_config()
    addons_dir = str(Path(cfg.paths.cgi_studio_kit_root) / "blender_addons")
    expr = (
        f"import json, sys, bpy; sys.path.insert(0, r'{addons_dir}'); "
        "from cgi_studio_cinematography import ops; "
        "s = bpy.context.scene; "
        "r1 = ops.apply_compositor_preset(s, {'preset': 'western_master'}); "
        "r2 = ops.apply_compositor_preset(s, {'preset': 'noir_contrast'}); "
        "r3 = ops.apply_compositor_preset(s, {'preset': 'none'}); "
        "print('COMP_TEST_OK:' + json.dumps([r1, r2, r3]))"
    )
    proc = subprocess.run(
        [cfg.paths.blender_exe, "--background", "--python-exit-code", "1", "--python-expr", expr],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Blender compositor preset failed:\n{proc.stdout}\n{proc.stderr}"
    line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("COMP_TEST_OK:")), None)
    assert line is not None, proc.stdout
    results = json.loads(line.split("COMP_TEST_OK:", 1)[1])
    assert results[0]["enabled"] is True and "CompositorNodeGlare" in results[0]["nodes"]
    assert results[1]["enabled"] is True and "CompositorNodeColorBalance" in results[1]["nodes"]
    assert results[2]["enabled"] is False
