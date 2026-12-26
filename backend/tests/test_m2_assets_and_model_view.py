"""M2 verification tests: Crow in the Saloon seeder, real Blender GLB builds, GLB serving, 3D snapshot annotations."""

from __future__ import annotations

import base64
import io
import json
import struct
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.config import default_repo_root, load_studio_config
from app.contracts import AssetSpec
from app.main import create_app
from app.workers.blender_backend import BlenderBackend


def _parse_glb_json(glb_path: Path) -> dict:
    data = glb_path.read_bytes()
    assert len(data) >= 20
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(data)
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    assert chunk_type == 0x4E4F534A  # JSON
    return json.loads(data[20 : 20 + chunk_len].decode("utf-8"))


def test_seed_crow_saloon_and_build_real_glb_assets(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    projects_root = tmp_path / "projects"

    with TestClient(create_app(cfg, projects_root=projects_root, mock_agy=True)) as client:
        r_seed = client.post("/api/projects/seed/crow-in-the-saloon")
        assert r_seed.status_code == 200
        proj = r_seed.json()
        assert len(proj["assets"]) == 2
        assert len(proj["scenes"]) == 1
        assert len(proj["shots"]) == 5
        assert sum(s["duration_frames"] for s in proj["shots"]) == 408

        pdir = projects_root / "crow-in-the-saloon"
        kit_root = Path(cfg.paths.cgi_studio_kit_root)
        backend = BlenderBackend(cfg.paths.blender_exe, cfg.paths.ffmpeg_exe, cfg.paths.ffprobe_exe, project_root=pdir)

        # Build Saloon Interior
        saloon_asset = AssetSpec.model_validate(next(a for a in proj["assets"] if a["id"] == "saloon_interior"))
        res_saloon = backend.build_asset(saloon_asset, kit_root, lambda _l: None)
        assert res_saloon.succeeded, res_saloon.error
        assert res_saloon.blend_path is not None and res_saloon.blend_path.stat().st_size > 0
        assert res_saloon.glb_path is not None and res_saloon.glb_path.stat().st_size > 0
        saloon_gltf = _parse_glb_json(res_saloon.glb_path)
        saloon_nodes = {n.get("name", "") for n in saloon_gltf.get("nodes", [])}
        assert "Door_Left_Hinge" in saloon_nodes
        assert "Door_Right_Hinge" in saloon_nodes

        # Build Cowboy Crow (rigged)
        crow_asset = AssetSpec.model_validate(next(a for a in proj["assets"] if a["id"] == "cowboy_crow"))
        res_crow = backend.build_asset(crow_asset, kit_root, lambda _l: None)
        assert res_crow.succeeded, res_crow.error
        assert res_crow.blend_path is not None and res_crow.blend_path.stat().st_size > 0
        assert res_crow.glb_path is not None and res_crow.glb_path.stat().st_size > 0
        crow_gltf = _parse_glb_json(res_crow.glb_path)
        assert len(crow_gltf.get("skins", [])) >= 1
        crow_nodes = {n.get("name", "") for n in crow_gltf.get("nodes", [])}
        for required_node in ("CowboyCrow_Rig", "Hat_Ctrl", "Head", "Beak_Lower", "Hand_R", "Foot_L", "Foot_R"):
            assert required_node in crow_nodes, f"Missing node {required_node} in {sorted(crow_nodes)}"

        # Serve GLB over REST & block traversal
        r_glb = client.get("/api/projects/crow-in-the-saloon/files/assets/cowboy_crow/cowboy_crow.glb")
        assert r_glb.status_code == 200
        assert "model/gltf-binary" in r_glb.headers["content-type"]
        assert r_glb.content == res_crow.glb_path.read_bytes()

        r_bad = client.get("/api/projects/crow-in-the-saloon/files/..%2F..%2Fsecret.txt")
        assert r_bad.status_code in (400, 404)

        # 3D Snapshot Annotation composites drawn arrow pixels & enqueues agent_annotate
        img = Image.new("RGB", (320, 180), (20, 24, 32))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        r_ann = client.post(
            "/api/projects/crow-in-the-saloon/annotations/asset-snapshot",
            json={
                "asset_id": "cowboy_crow",
                "instruction_text": "Widen the hat brim slightly.",
                "snapshot_data_url": data_url,
                "drawn_strokes_json": [
                    {"tool": "arrow", "color": "#ef4444", "width": 4.0, "points": [[0.2, 0.3], [0.7, 0.5]]}
                ],
                "selected_plugins": [{"plugin_id": "cgi_studio_cinematography"}],
            },
        )
        assert r_ann.status_code == 202
        ann = r_ann.json()["annotation"]
        job = r_ann.json()["job"]
        assert job["kind"] == "agent_annotate"
        assert job["target_key"] == "asset:cowboy_crow"

        clean_bytes = (pdir / ann["clean_frame_path"]).read_bytes()
        annotated_bytes = (pdir / ann["annotated_frame_path"]).read_bytes()
        assert clean_bytes != annotated_bytes
        assert (pdir / f"annotations/{ann['annotation_id']}/packet.json").exists()
