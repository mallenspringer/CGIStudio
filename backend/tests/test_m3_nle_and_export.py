"""M3 verification tests: all 5 Blender shot scripts, thumbnails, and ffmpeg MP4 export."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import default_repo_root, load_studio_config
from app.contracts import AssetSpec
from app.main import create_app
from app.workers.blender_backend import BlenderBackend, probe_video


def _wait_until(predicate: Any, timeout: float = 120.0, interval: float = 0.25) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_all_five_shots_render_thumbnails_and_export_mp4(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    projects_root = tmp_path / "projects"

    with TestClient(create_app(cfg, projects_root=projects_root, mock_agy=True)) as client:
        r_seed = client.post("/api/projects/seed/crow-in-the-saloon")
        assert r_seed.status_code == 200
        proj = r_seed.json()
        pdir = projects_root / "crow-in-the-saloon"
        kit_root = Path(cfg.paths.cgi_studio_kit_root)

        backend = BlenderBackend(cfg.paths.blender_exe, cfg.paths.ffmpeg_exe, cfg.paths.ffprobe_exe, project_root=pdir)
        for asset_raw in proj["assets"]:
            res = backend.build_asset(AssetSpec.model_validate(asset_raw), kit_root, lambda _l: None)
            assert res.succeeded, res.error

        # Render all 5 shot scripts at 4 frames each (20 total frames) via REST API
        job_ids: list[str] = []
        for idx in range(1, 6):
            sid = f"shot_0{idx}"
            r = client.post(
                f"/api/projects/crow-in-the-saloon/shots/{sid}/render",
                json={"tier": "blocking", "max_frames": 4},
            )
            assert r.status_code == 202
            job_ids.append(r.json()["id"])

        assert _wait_until(
            lambda: all(
                client.get(f"/api/projects/crow-in-the-saloon/jobs/{jid}").json()["status"]
                in ("succeeded", "failed", "canceled")
                for jid in job_ids
            ),
            timeout=150.0,
        )
        for jid in job_ids:
            job = client.get(f"/api/projects/crow-in-the-saloon/jobs/{jid}").json()
            assert job["status"] == "succeeded", job

        # Verify each shot summary has proxy + 3 thumbnails
        updated_proj = client.get("/api/projects/crow-in-the-saloon").json()
        for shot in updated_proj["shots"]:
            assert shot["status"] == "ready"
            assert "blocking" in shot["proxy_paths"]
            assert (pdir / shot["proxy_paths"]["blocking"]).exists()
            assert len(shot["thumbnails"]["blocking"]) == 3
            for rel_thumb in shot["thumbnails"]["blocking"]:
                assert (pdir / rel_thumb).exists()

        # Export concatenated MP4 across all 5 shots
        r_exp = client.post("/api/projects/crow-in-the-saloon/export", json={"tier": "blocking"})
        assert r_exp.status_code == 202
        exp_job_id = r_exp.json()["id"]
        assert _wait_until(
            lambda: client.get(f"/api/projects/crow-in-the-saloon/jobs/{exp_job_id}").json()["status"]
            in ("succeeded", "failed", "canceled"),
            timeout=60.0,
        )
        exp_job = client.get(f"/api/projects/crow-in-the-saloon/jobs/{exp_job_id}").json()
        assert exp_job["status"] == "succeeded", exp_job

        r_list = client.get("/api/projects/crow-in-the-saloon/exports")
        assert r_list.status_code == 200
        exports = r_list.json()
        assert len(exports) == 1
        export_path = pdir / exports[0]["rel_path"]
        assert export_path.exists()

        probe = probe_video(export_path, cfg.paths.ffprobe_exe)
        stream = probe["streams"][0]
        assert stream["codec_name"] == "h264"
        assert stream["width"] == 960
        assert stream["height"] == 540
        assert stream["avg_frame_rate"] == "24/1"
        assert str(stream["nb_read_frames"]) == "20"
