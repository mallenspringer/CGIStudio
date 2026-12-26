"""M5 verification tests: plugin smoke-tester, homebrew authoring flow, and dynamic shot plugin dispatch."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import default_repo_root, load_studio_config
from app.contracts import AssetSpec, JobRecord
from app.main import create_app
from app.services.plugin_discovery import PluginDiscoveryService
from app.services.plugin_validator import smoke_test_blender_plugin
from app.workers.blender_backend import BlenderBackend


def _wait_until(predicate: Any, timeout: float = 90.0, interval: float = 0.2) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_smoke_test_real_blender_for_cinematography_and_dust_motes(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects")) as client:
        for pid in ("cgi_studio_cinematography", "western_dust_motes"):
            res = client.post(f"/api/plugins/{pid}/smoke-test")
            assert res.status_code == 200
            body = res.json()
            assert body["passed"] is True, body
            assert body["manual_ui_registered"] is True, body
            assert len(body["checked_operations"]) >= 2


def test_author_plugin_flow_smoke_tests_and_broadcasts_plugins_refreshed(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    real_schema = Path(cfg.paths.cgi_studio_kit_root) / "schemas" / "plugin-manifest.schema.json"

    kit = tmp_path / "kit"
    (kit / "schemas").mkdir(parents=True)
    (kit / "blender_addons").mkdir(parents=True)
    (kit / "schemas" / "plugin-manifest.schema.json").write_text(
        real_schema.read_text(encoding="utf-8"), encoding="utf-8"
    )

    def author_handler(
        _job: JobRecord,
        _pdir: Path,
        progress_cb: Any,
        _cancel: threading.Event,
    ) -> dict[str, Any]:
        pdir = kit / "blender_addons" / "gobo_light_helper"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "manifest.json").write_text(
            json.dumps(
                {
                    "id": "gobo_light_helper",
                    "name": "Gobo Light Helper",
                    "version": "0.1.0",
                    "engine": "blender",
                    "engine_min_version": "5.2.0",
                    "categories": ["lighting"],
                    "description": "Adds a directional spot gobo key light.",
                    "entry_module": "gobo_light_helper",
                    "manual_ui_panel": True,
                    "operations": [
                        {
                            "id": "add_gobo_spot",
                            "label": "Add Gobo Spot",
                            "callable": "add_gobo_spot",
                            "description": "Creates a dramatic spot light.",
                            "params": {"energy": {"type": "float", "default": 500.0, "min": 50.0, "max": 5000.0}},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (pdir / "ops.py").write_text(
            "import bpy\n"
            "def add_gobo_spot(scene, params=None):\n"
            "    cfg = params or {}\n"
            "    ld = bpy.data.lights.new('GoboSpot_Data', type='SPOT')\n"
            "    ld.energy = float(cfg.get('energy', 500.0))\n"
            "    obj = bpy.data.objects.new('GoboSpot', ld)\n"
            "    scene.collection.objects.link(obj)\n"
            "    return {'light': obj.name, 'energy': ld.energy}\n",
            encoding="utf-8",
        )
        (pdir / "__init__.py").write_text(
            "bl_info = {'name': 'Gobo Light Helper', 'blender': (5, 2, 0), 'version': (0, 1, 0)}\n"
            "def register(): pass\n"
            "def unregister(): pass\n",
            encoding="utf-8",
        )
        (pdir / "AGENT_API.md").write_text("# gobo_light_helper\n", encoding="utf-8")

        progress_cb(0.8, "Authored gobo_light_helper files")
        smoke = smoke_test_blender_plugin("gobo_light_helper", kit, cfg.paths.blender_exe)
        assert smoke.passed is True, smoke
        return {"plugin_id": "gobo_light_helper", "smoke_passed": True}

    with TestClient(
        create_app(
            cfg,
            projects_root=tmp_path / "projects",
            kit_root=kit,
            custom_handlers={"agent_author_plugin": author_handler},
        )
    ) as client:
        client.post("/api/projects/seed/crow-in-the-saloon")

        with client.websocket_connect("/ws/projects/crow-in-the-saloon") as ws:
            _ = ws.receive_json()  # snapshot
            r_auth = client.post(
                "/api/projects/crow-in-the-saloon/plugins/author",
                json={
                    "description": "Create a gobo spotlight helper plugin.",
                    "plugin_name_hint": "gobo_light_helper",
                    "target_plugin_id": "gobo_light_helper",
                },
            )
            assert r_auth.status_code == 202
            job_id = r_auth.json()["id"]

            assert _wait_until(
                lambda: client.get(f"/api/projects/crow-in-the-saloon/jobs/{job_id}").json()["status"]
                == "succeeded",
                timeout=60.0,
            )

        r_refresh = client.post("/api/plugins/refresh")
        assert r_refresh.status_code == 200
        ids = [p["id"] for p in r_refresh.json()["plugins"]]
        assert "gobo_light_helper" in ids
        assert PluginDiscoveryService(kit).get_plugin("gobo_light_helper") is not None


def test_western_dust_motes_applies_dynamically_in_shot_01(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    projects_root = tmp_path / "projects"

    with TestClient(create_app(cfg, projects_root=projects_root, mock_agy=True)) as client:
        proj = client.post("/api/projects/seed/crow-in-the-saloon").json()
        pdir = projects_root / "crow-in-the-saloon"
        kit_root = Path(cfg.paths.cgi_studio_kit_root)

        backend = BlenderBackend(cfg.paths.blender_exe, cfg.paths.ffmpeg_exe, cfg.paths.ffprobe_exe, project_root=pdir)
        for asset_raw in proj["assets"]:
            res = backend.build_asset(AssetSpec.model_validate(asset_raw), kit_root, lambda _l: None)
            assert res.succeeded, res.error

        r_ren = client.post(
            "/api/projects/crow-in-the-saloon/shots/shot_01/render",
            json={"tier": "blocking", "max_frames": 3},
        )
        assert r_ren.status_code == 202
        job_id = r_ren.json()["id"]
        assert _wait_until(
            lambda: client.get(f"/api/projects/crow-in-the-saloon/jobs/{job_id}").json()["status"] == "succeeded",
            timeout=60.0,
        )
        log = client.get(f"/api/projects/crow-in-the-saloon/jobs/{job_id}/log").json()["log"]
        assert "PLUGIN_APPLIED plugin=western_dust_motes op=spawn_dust_motes" in log
