"""M8 tests: Godot 4.7 plugin discovery, per-shot backend switch, and Movie Maker rendering."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import RenderTierConfig, default_repo_root, load_studio_config
from app.contracts import ProjectSpec, ShotSpec, ShotSummary
from app.main import create_app
from app.services.job_runner import compute_shot_input_hash
from app.workers.blender_backend import probe_video
from app.workers.godot_backend import GodotBackend, ensure_godot_stage_project


def test_godot_plugin_manifest_discovered(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects")) as client:
        res = client.get("/api/plugins")
        assert res.status_code == 200
        body = res.json()
        assert body["errors"] == []
        godot_plugin = next(
            (p for p in body["plugins"] if p["id"] == "godot_western_stage"),
            None,
        )
        assert godot_plugin is not None
        assert godot_plugin["engine"] == "godot"
        op_ids = {o["id"] for o in godot_plugin["operations"]}
        assert {"apply_saloon_atmosphere", "setup_stage_camera"} <= op_ids


def test_shot_backend_switch_api_and_hash_invalidation(tmp_path: Path) -> None:
    pdir = tmp_path / "projects" / "g-test"
    (pdir / "shots" / "shot_01").mkdir(parents=True)
    spec = ShotSpec(shot_id="shot_01", scene_id="scene_01", description="Test", duration_frames=24)
    summary = ShotSummary(
        id="shot_01",
        scene_id="scene_01",
        name="Shot 01",
        order=1,
        duration_frames=24,
        backend="blender",
        script_path="shots/shot_01/render_shot_01.py",
        spec_path="shots/shot_01/shot.json",
        status="ready",
        dirty=False,
    )
    proj = ProjectSpec(project_id="g-test", title="G Test", shots=[summary])
    tier = load_studio_config().render_tiers["blocking"].model_dump()

    h_blender = compute_shot_input_hash(pdir, proj, spec, "blocking", tier, backend_name="blender")
    h_godot = compute_shot_input_hash(pdir, proj, spec, "blocking", tier, backend_name="godot")
    assert h_blender != h_godot

    with TestClient(create_app(projects_root=tmp_path / "projects", mock_agy=True)) as client:
        assert client.post("/api/projects", json={"project_id": "g-api", "title": "G API"}).status_code == 201
        assert client.put(
            "/api/projects/g-api/shots",
            json={"shot": summary.model_dump(), "shot_spec": spec.model_dump()},
        ).status_code == 200

        r = client.patch("/api/projects/g-api/shots/shot_01/backend", json={"backend": "godot"})
        assert r.status_code == 200
        updated = r.json()
        assert updated["backend"] == "godot"
        assert updated["dirty"] is True
        assert updated["status"] == "dirty"

        bad = client.patch("/api/projects/g-api/shots/shot_01/backend", json={"backend": "unreal"})
        assert bad.status_code == 422


def test_godot_stage_project_and_real_movie_maker_render(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    godot_exe = Path(cfg.paths.godot_console_exe)
    if not godot_exe.exists():
        pytest.skip(f"Godot_console.exe not found at {godot_exe}")

    kit_root = Path(cfg.paths.cgi_studio_kit_root)
    stage_dir = ensure_godot_stage_project(
        tmp_path / "godot_stage",
        kit_root=kit_root,
        width=640,
        height=360,
        fps=24,
    )
    assert (stage_dir / "project.godot").exists()
    assert (stage_dir / "scenes" / "stage.tscn").exists()
    assert (stage_dir / "scripts" / "stage_runner.gd").exists()
    assert (stage_dir / "addons" / "godot_western_stage" / "stage_helper.gd").exists()

    shot = ShotSpec(shot_id="shot_01", scene_id="scene_01", description="Godot smoke", duration_frames=4, fps=24)
    tier = RenderTierConfig(width=640, height=360, fps=24, engine="GODOT_FORWARD_PLUS", samples=1, proxy_gop=6)
    backend = GodotBackend(
        str(godot_exe),
        ffmpeg_exe=cfg.paths.ffmpeg_exe,
        ffprobe_exe=cfg.paths.ffprobe_exe,
        project_root=tmp_path,
    )
    logs: list[str] = []
    res = backend.render_shot(
        shot,
        tier,
        kit_root=kit_root,
        progress_cb=lambda _p, ln: logs.append(ln),
        cancel_event=threading.Event(),
        tier_name="blocking",
        max_frames=4,
    )
    assert res.succeeded, f"Godot render failed: {res.error}\nLogs:\n" + "\n".join(logs[-20:])
    assert res.proxy_mp4_path is not None and res.proxy_mp4_path.exists()
    assert res.frame_count >= 4

    meta = probe_video(res.proxy_mp4_path, cfg.paths.ffprobe_exe)
    stream = meta["streams"][0]
    assert stream["codec_name"] == "h264"
    assert int(stream["width"]) == 640
    assert int(stream["height"]) == 360
