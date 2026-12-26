"""M1 verification tests: plugin discovery, project CRUD, FIFO/GPU concurrency, cancel, WebSocket."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import default_repo_root, load_studio_config
from app.contracts import JobRecord
from app.main import create_app
from app.services.plugin_discovery import PluginDiscoveryService


def _wait_until(predicate: Any, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_plugin_discovery_returns_cinematography_and_handles_invalid_manifests(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects")) as client:
        res = client.get("/api/plugins")
        assert res.status_code == 200
        body = res.json()
        assert body["errors"] == []
        ids = [p["id"] for p in body["plugins"]]
        assert "cgi_studio_cinematography" in ids

        detail = client.get("/api/plugins/cgi_studio_cinematography")
        assert detail.status_code == 200
        op_ids = {op["id"] for op in detail.json()["operations"]}
        assert {
            "configure_camera",
            "add_handheld_shake",
            "apply_lighting_rig",
            "apply_agx_grade",
            "apply_compositor_preset",
        } <= op_ids
        assert client.get("/api/plugins/does_not_exist").status_code == 404

    # Synthetic kit with 1 valid + 1 malformed manifest
    kit = tmp_path / "kit"
    valid_dir = kit / "blender_addons" / "sample_plugin"
    bad_dir = kit / "blender_addons" / "broken_plugin"
    schema_dir = kit / "schemas"
    valid_dir.mkdir(parents=True)
    bad_dir.mkdir(parents=True)
    schema_dir.mkdir(parents=True)

    real_schema = Path(cfg.paths.cgi_studio_kit_root) / "schemas" / "plugin-manifest.schema.json"
    (schema_dir / "plugin-manifest.schema.json").write_text(
        real_schema.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (valid_dir / "manifest.json").write_text(
        json.dumps(
            {
                "id": "sample_plugin",
                "name": "Sample Plugin",
                "version": "1.0.0",
                "engine": "blender",
                "engine_min_version": "5.2.0",
                "categories": ["vfx"],
                "description": "Valid test plugin.",
                "entry_module": "sample_plugin",
                "operations": [
                    {"id": "op_1", "label": "Op 1", "callable": "run", "description": "Test op"}
                ],
            }
        ),
        encoding="utf-8",
    )
    (bad_dir / "manifest.json").write_text("{not valid json", encoding="utf-8")

    result = PluginDiscoveryService(kit).discover()
    assert [p.id for p in result.plugins] == ["sample_plugin"]
    assert len(result.errors) == 1
    assert "broken_plugin" in result.errors[0]["path"]


def test_project_scene_shot_crud_and_path_traversal_rejected(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects")) as client:
        # Reject path traversal & bad identifiers
        assert client.post("/api/projects", json={"project_id": "../escape", "title": "Bad"}).status_code == 400
        assert client.post("/api/projects", json={"project_id": "UPPER BAD", "title": "Bad"}).status_code == 400

        # Create & list
        r_create = client.post(
            "/api/projects",
            json={"project_id": "crow-test", "title": "Crow Test", "fps": 24},
        )
        assert r_create.status_code == 201
        assert client.post("/api/projects", json={"project_id": "crow-test", "title": "Dup"}).status_code == 409

        r_list = client.get("/api/projects")
        assert r_list.status_code == 200
        assert [p["project_id"] for p in r_list.json()] == ["crow-test"]

        # Upsert scene
        r_scene = client.put(
            "/api/projects/crow-test/scenes",
            json={"id": "scene_01", "name": "Saloon Entrance", "order": 1, "color": "#d97706", "shot_ids": []},
        )
        assert r_scene.status_code == 200
        assert r_scene.json()["scenes"][0]["id"] == "scene_01"

        # Upsert shot (creates default shot.json automatically)
        r_shot = client.put(
            "/api/projects/crow-test/shots",
            json={
                "shot": {
                    "id": "shot_01",
                    "scene_id": "scene_01",
                    "name": "01 — Batwing Doors",
                    "order": 1,
                    "duration_frames": 96,
                    "script_path": "shots/shot_01/render_shot_01.py",
                    "spec_path": "shots/shot_01/shot.json",
                }
            },
        )
        assert r_shot.status_code == 200
        proj = r_shot.json()
        assert proj["scenes"][0]["shot_ids"] == ["shot_01"]

        # Read & update shot spec
        r_spec = client.get("/api/projects/crow-test/shots/shot_01/spec")
        assert r_spec.status_code == 200
        spec = r_spec.json()
        spec["camera"]["focal_length_mm"] = 85.0
        r_put = client.put("/api/projects/crow-test/shots/shot_01/spec", json=spec)
        assert r_put.status_code == 200
        assert r_put.json()["camera"]["focal_length_mm"] == 85.0


def test_concurrency_fifo_per_target(tmp_path: Path) -> None:
    events: list[str] = []
    lock = threading.Lock()

    def handler(job: JobRecord, _pdir: Path, progress_cb: Any, _cancel: threading.Event) -> dict[str, Any]:
        with lock:
            events.append(f"start:{job.id}")
        progress_cb(0.5, f"running {job.id}")
        time.sleep(0.08)
        with lock:
            events.append(f"end:{job.id}")
        return {"ok": True}

    cfg = load_studio_config(default_repo_root())
    handlers = {"agent_annotate": handler, "render_shot": handler}
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects", custom_handlers=handlers)) as client:
        client.post("/api/projects", json={"project_id": "fifo-demo", "title": "FIFO"})
        runner = client.app.state.job_manager.get_runner("fifo-demo")  # type: ignore[attr-defined]
        j1 = runner.enqueue("agent_annotate", "shot:shot_01", priority=100, job_id="j1")
        j2 = runner.enqueue("render_shot", "shot:shot_01", priority=10, job_id="j2")

        assert _wait_until(
            lambda: all(
                runner.store.get(jid).status == "succeeded"  # type: ignore[union-attr]
                for jid in (j1.id, j2.id)
            )
        )
        assert events == ["start:j1", "end:j1", "start:j2", "end:j2"]


def test_concurrency_agent_and_gpu_render_run_in_parallel_on_different_shots(tmp_path: Path) -> None:
    barrier = threading.Barrier(2, timeout=5.0)

    def barrier_handler(job: JobRecord, _pdir: Path, progress_cb: Any, _cancel: threading.Event) -> dict[str, Any]:
        progress_cb(0.25, f"{job.id} waiting at barrier")
        barrier.wait()
        progress_cb(1.0, f"{job.id} passed barrier")
        return {"parallel": True}

    cfg = load_studio_config(default_repo_root())
    handlers = {"render_shot": barrier_handler, "agent_annotate": barrier_handler}
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects", custom_handlers=handlers)) as client:
        client.post("/api/projects", json={"project_id": "par-demo", "title": "Parallel"})
        r1 = client.post(
            "/api/projects/par-demo/jobs",
            json={"kind": "render_shot", "target_key": "shot:shot_01"},
        )
        r2 = client.post(
            "/api/projects/par-demo/jobs",
            json={"kind": "agent_annotate", "target_key": "shot:shot_02"},
        )
        j1_id = r1.json()["id"]
        j2_id = r2.json()["id"]

        assert _wait_until(
            lambda: client.get(f"/api/projects/par-demo/jobs/{j1_id}").json()["status"] == "succeeded"
            and client.get(f"/api/projects/par-demo/jobs/{j2_id}").json()["status"] == "succeeded"
        )


def test_concurrency_single_gpu_render_slot(tmp_path: Path) -> None:
    lock = threading.Lock()
    active_gpu = 0
    max_gpu_seen = 0

    def gpu_handler(_job: JobRecord, _pdir: Path, progress_cb: Any, _cancel: threading.Event) -> dict[str, Any]:
        nonlocal active_gpu, max_gpu_seen
        with lock:
            active_gpu += 1
            max_gpu_seen = max(max_gpu_seen, active_gpu)
        try:
            progress_cb(0.5, "rendering frame")
            time.sleep(0.12)
        finally:
            with lock:
                active_gpu -= 1
        return {"gpu": True}

    cfg = load_studio_config(default_repo_root())
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects", custom_handlers={"render_shot": gpu_handler})) as client:
        client.post("/api/projects", json={"project_id": "gpu-demo", "title": "GPU Lock"})
        r1 = client.post("/api/projects/gpu-demo/jobs", json={"kind": "render_shot", "target_key": "shot:shot_01"})
        r2 = client.post("/api/projects/gpu-demo/jobs", json={"kind": "render_shot", "target_key": "shot:shot_03"})
        j1_id = r1.json()["id"]
        j2_id = r2.json()["id"]

        assert _wait_until(
            lambda: client.get(f"/api/projects/gpu-demo/jobs/{j1_id}").json()["status"] == "succeeded"
            and client.get(f"/api/projects/gpu-demo/jobs/{j2_id}").json()["status"] == "succeeded"
        )
        assert max_gpu_seen == 1


def test_job_cancellation_queued_and_running(tmp_path: Path) -> None:
    started = threading.Event()
    queued_ran = threading.Event()

    def slow_handler(job: JobRecord, _pdir: Path, _cb: Any, cancel_event: threading.Event) -> dict[str, Any]:
        if job.target_key == "shot:shot_01" and job.kind == "agent_annotate":
            started.set()
            cancel_event.wait(timeout=5.0)
            raise InterruptedError("canceled by test")
        queued_ran.set()
        return {"should_not_run": True}

    cfg = load_studio_config(default_repo_root())
    handlers = {"agent_annotate": slow_handler, "render_shot": slow_handler}
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects", custom_handlers=handlers)) as client:
        client.post("/api/projects", json={"project_id": "cancel-demo", "title": "Cancel"})
        j1 = client.post("/api/projects/cancel-demo/jobs", json={"kind": "agent_annotate", "target_key": "shot:shot_01"}).json()["id"]
        j2 = client.post("/api/projects/cancel-demo/jobs", json={"kind": "render_shot", "target_key": "shot:shot_01"}).json()["id"]

        assert started.wait(timeout=3.0)
        # Cancel queued j2 first, then running j1
        c2 = client.post(f"/api/projects/cancel-demo/jobs/{j2}/cancel")
        assert c2.status_code == 200 and c2.json()["canceled"] is True
        c1 = client.post(f"/api/projects/cancel-demo/jobs/{j1}/cancel")
        assert c1.status_code == 200 and c1.json()["canceled"] is True

        assert _wait_until(
            lambda: client.get(f"/api/projects/cancel-demo/jobs/{j1}").json()["status"] == "canceled"
            and client.get(f"/api/projects/cancel-demo/jobs/{j2}").json()["status"] == "canceled"
        )
        assert not queued_ran.is_set()


def test_websocket_streams_job_lifecycle_events(tmp_path: Path) -> None:
    def quick_handler(_job: JobRecord, _pdir: Path, progress_cb: Any, _cancel: threading.Event) -> dict[str, Any]:
        progress_cb(0.5, "halfway")
        return {"done": True}

    cfg = load_studio_config(default_repo_root())
    with TestClient(create_app(cfg, projects_root=tmp_path / "projects", custom_handlers={"agent_chat": quick_handler})) as client:
        client.post("/api/projects", json={"project_id": "ws-demo", "title": "WS Demo"})

        with client.websocket_connect("/ws/projects/ws-demo") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["project_id"] == "ws-demo"

            r_job = client.post(
                "/api/projects/ws-demo/jobs",
                json={"kind": "agent_chat", "target_key": "chat:main", "payload": {"prompt": "hi"}},
            )
            assert r_job.status_code == 202
            job_id = r_job.json()["id"]

            seen_types: list[str] = []
            for _ in range(10):
                evt = ws.receive_json()
                seen_types.append(evt["type"])
                if evt["type"] == "job_finished":
                    assert evt["job"]["id"] == job_id
                    assert evt["job"]["status"] == "succeeded"
                    break

            assert "job_enqueued" in seen_types
            assert "job_started" in seen_types
            assert "job_progress" in seen_types
            assert "job_finished" in seen_types

        log_res = client.get(f"/api/projects/ws-demo/jobs/{job_id}/log")
        assert log_res.status_code == 200
        assert "halfway" in log_res.json()["log"]
