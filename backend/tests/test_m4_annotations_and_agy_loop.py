"""M4 verification tests: shot annotations, stroke compositing, auto-chained re-render, and Director Chat."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import default_repo_root, load_studio_config
from app.contracts import AssetSpec
from app.main import create_app
from app.workers.blender_backend import BlenderBackend


def _wait_until(predicate: Any, timeout: float = 120.0, interval: float = 0.2) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_shot_annotation_extracts_frame_composites_strokes_and_chains_rerender(tmp_path: Path) -> None:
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

        # Pre-render shot_03 (4 frames) so frame extraction has lossless PNGs
        r_pre = client.post(
            "/api/projects/crow-in-the-saloon/shots/shot_03/render",
            json={"tier": "blocking", "max_frames": 4},
        )
        assert r_pre.status_code == 202
        pre_id = r_pre.json()["id"]
        assert _wait_until(
            lambda: client.get(f"/api/projects/crow-in-the-saloon/jobs/{pre_id}").json()["status"] == "succeeded",
            timeout=60.0,
        )

        # Submit drawn arrow annotation with plugin tag -> auto-chains render_shot!
        r_ann = client.post(
            "/api/projects/crow-in-the-saloon/annotations",
            json={
                "scene_id": "scene_01",
                "shot_id": "shot_03",
                "frame_in_shot": 2,
                "timecode_in_shot_sec": 2 / 24,
                "global_timecode_sec": (96 + 60 + 2) / 24,
                "instruction_text": "Boost warm rim light on the hat brim.",
                "drawn_strokes_json": [
                    {"tool": "arrow", "color": "#ef4444", "width": 5.0, "points": [[0.25, 0.25], [0.6, 0.45]]}
                ],
                "selected_plugins": [{"plugin_id": "cgi_studio_cinematography", "operation_id": "apply_lighting_rig"}],
                "requested_render_tier": "blocking",
                "auto_render": True,
                "max_frames": 4,
            },
        )
        assert r_ann.status_code == 202
        ann = r_ann.json()["annotation"]
        ann_job_id = r_ann.json()["job"]["id"]

        clean_bytes = (pdir / ann["clean_frame_path"]).read_bytes()
        annotated_bytes = (pdir / ann["annotated_frame_path"]).read_bytes()
        assert clean_bytes != annotated_bytes
        assert (pdir / f"annotations/{ann['annotation_id']}/packet.json").exists()

        # Wait for agent_annotate AND its auto-chained render_shot to succeed
        assert _wait_until(
            lambda: client.get(f"/api/projects/crow-in-the-saloon/jobs/{ann_job_id}").json()["status"] == "succeeded",
            timeout=30.0,
        )
        ann_job = client.get(f"/api/projects/crow-in-the-saloon/jobs/{ann_job_id}").json()
        import json

        result = json.loads(ann_job["result_json"])
        chained_id = result["chained_job_id"]
        assert chained_id is not None
        assert _wait_until(
            lambda: client.get(f"/api/projects/crow-in-the-saloon/jobs/{chained_id}").json()["status"] == "succeeded",
            timeout=60.0,
        )


def test_queued_multi_shot_annotations_and_director_chat(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    projects_root = tmp_path / "projects"

    with TestClient(create_app(cfg, projects_root=projects_root, mock_agy=True)) as client:
        client.post("/api/projects/seed/crow-in-the-saloon")

        # Queue 2 annotations back-to-back using fallback PNG snapshot (auto_render=False for speed)
        import base64, io
        from PIL import Image

        img = Image.new("RGB", (160, 90), (15, 18, 22))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        snap = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        ids = []
        for sid in ("shot_01", "shot_02"):
            r = client.post(
                "/api/projects/crow-in-the-saloon/annotations",
                json={
                    "shot_id": sid,
                    "frame_in_shot": 0,
                    "instruction_text": f"Note on {sid}",
                    "snapshot_data_url": snap,
                    "auto_render": False,
                },
            )
            assert r.status_code == 202
            ids.append(r.json()["job"]["id"])

        assert _wait_until(
            lambda: all(
                client.get(f"/api/projects/crow-in-the-saloon/jobs/{jid}").json()["status"] == "succeeded"
                for jid in ids
            ),
            timeout=30.0,
        )
        assert len(client.get("/api/projects/crow-in-the-saloon/annotations").json()) == 2

        # Director Chat persists history & streams WS reply
        with client.websocket_connect("/ws/projects/crow-in-the-saloon") as ws:
            _ = ws.receive_json()  # snapshot
            r_chat = client.post(
                "/api/projects/crow-in-the-saloon/chat",
                json={"message": "Make the saloon moodier."},
            )
            assert r_chat.status_code == 202

            roles_seen: list[str] = []
            for _ in range(12):
                evt = ws.receive_json()
                if evt["type"] == "chat_message":
                    roles_seen.append(evt["message"]["role"])
                    if "assistant" in roles_seen:
                        break
            assert "user" in roles_seen
            assert "assistant" in roles_seen

        hist = client.get("/api/projects/crow-in-the-saloon/chat").json()
        assert hist["conversation_id"] == "mock_conv_001"
        assert len(hist["messages"]) == 2
