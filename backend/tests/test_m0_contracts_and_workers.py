"""M0 verification tests: config, Phase 0 contracts, plugin schema, FIFO queue, agy mock, API."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import default_repo_root, load_studio_config
from app.contracts import (
    AnnotationPacket,
    AudioAnalysis,
    JobRecord,
    PluginManifest,
    ProjectSpec,
    ShotSpec,
)
from app.db import JobQueueStore
from app.main import create_app
from app.workers.agy_worker import AgyWorker


def test_load_studio_config_resolves_blender() -> None:
    cfg = load_studio_config(default_repo_root())
    assert cfg.paths.blender_exe == r"J:\Blender\blender.exe"
    assert "blocking" in cfg.render_tiers
    assert cfg.render_tiers["blocking"].width == 960
    assert cfg.render_tiers["blocking"].height == 540
    assert cfg.render_tiers["blocking"].proxy_gop == 6


def test_phase0_contracts_roundtrip() -> None:
    proj = ProjectSpec(
        project_id="crow-in-the-saloon",
        title="Crow in the Saloon",
        fps=24,
        assets=[
            {
                "id": "saloon_interior",
                "name": "Old Western Saloon",
                "kind": "set",
                "script_path": "assets/saloon_interior/build_saloon_interior.py",
            }
        ],
        scenes=[
            {
                "id": "scene_01",
                "name": "Saloon Entrance",
                "order": 1,
                "shot_ids": ["shot_01"],
            }
        ],
        shots=[
            {
                "id": "shot_01",
                "scene_id": "scene_01",
                "name": "01 — Batwing Doors",
                "order": 1,
                "duration_frames": 96,
                "script_path": "shots/shot_01/render_shot_01.py",
                "spec_path": "shots/shot_01/shot.json",
            }
        ],
    )
    assert ProjectSpec.model_validate_json(proj.model_dump_json()) == proj

    shot = ShotSpec(
        shot_id="shot_01",
        scene_id="scene_01",
        description="Silhouette entrance through batwing doors.",
        duration_frames=96,
        fps=24,
        asset_refs=["saloon_interior", "cowboy_crow"],
    )
    assert ShotSpec.model_validate_json(shot.model_dump_json()) == shot

    ann = AnnotationPacket(
        annotation_id="ann_001",
        project_id="crow-in-the-saloon",
        scene_id="scene_01",
        shot_id="shot_01",
        frame_in_shot=24,
        timecode_in_shot_sec=1.0,
        global_timecode_sec=1.0,
        instruction_text="Boost rim light.",
        drawn_strokes_json=[
            {"tool": "arrow", "color": "#ef4444", "width": 4, "points": [[0.2, 0.3], [0.5, 0.4]]}
        ],
        selected_plugins=[{"plugin_id": "cgi_studio_cinematography", "operation_id": "apply_lighting_rig"}],
        created_at_utc="2026-12-26T14:00:00Z",
    )
    assert AnnotationPacket.model_validate_json(ann.model_dump_json()) == ann

    # Out-of-range stroke coordinates must fail validation
    with pytest.raises(ValidationError):
        AnnotationPacket(
            annotation_id="ann_bad",
            project_id="crow-in-the-saloon",
            drawn_strokes_json=[
                {"tool": "pen", "points": [[1.25, 0.5]]}
            ],
            created_at_utc="2026-12-26T14:00:00Z",
        )

    job = JobRecord(
        id="job_1",
        kind="render_shot",
        target_key="shot:shot_01",
        created_at="2026-12-26T14:00:00Z",
    )
    assert JobRecord.model_validate_json(job.model_dump_json()) == job

    audio = AudioAnalysis(
        track_id="theme_01",
        duration_sec=12.0,
        sample_rate=44100,
        bpm=92.0,
        beats_sec=[0.652, 1.304],
        waveform_peaks=[0.1, 0.5],
    )
    assert AudioAnalysis.model_validate_json(audio.model_dump_json()) == audio


def test_kit_cinematography_manifest_validates_against_schema_and_model() -> None:
    cfg = load_studio_config(default_repo_root())
    kit_root = Path(cfg.paths.cgi_studio_kit_root)
    schema_path = kit_root / "schemas" / "plugin-manifest.schema.json"
    manifest_path = kit_root / "blender_addons" / "cgi_studio_cinematography" / "manifest.json"

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    manifest_raw = json.loads(manifest_path.read_text(encoding="utf-8"))

    jsonschema.validate(instance=manifest_raw, schema=schema)
    manifest = PluginManifest.model_validate(manifest_raw)
    assert manifest.id == "cgi_studio_cinematography"
    assert len(manifest.operations) >= 5


def test_job_queue_fifo_per_target_and_single_gpu_lock(tmp_path: Path) -> None:
    store = JobQueueStore(tmp_path / "studio.db")

    # Enqueue two jobs on shot_01 (second has HIGHER priority to verify FIFO cannot be jumped)
    j1 = store.enqueue("agent_annotate", "shot:shot_01", priority=100, job_id="j1")
    j2 = store.enqueue("render_shot", "shot:shot_01", priority=10, job_id="j2")
    j3 = store.enqueue("agent_annotate", "shot:shot_02", priority=50, job_id="j3")
    j4 = store.enqueue("render_shot", "shot:shot_03", priority=20, job_id="j4")

    # First claim must respect FIFO on shot_01 (j1 runs before j2 even though j2 has priority 10).
    # Among eligible earliest-per-target jobs: j4 (prio 20), j3 (prio 50), j1 (prio 100)
    first = store.acquire_next_runnable(active_target_keys=set(), gpu_busy=False)
    assert first is not None and first.id == j4.id

    # While GPU is busy running j4 (shot_03):
    # - j2 (shot_01) is blocked by j1 (FIFO) AND gpu_busy
    # - j3 (shot_02, non-GPU agent job) CAN run concurrently!
    second = store.acquire_next_runnable(active_target_keys=set(), gpu_busy=True)
    assert second is not None and second.id == j3.id

    # j1 (shot_01, non-GPU agent job) CAN run concurrently too
    third = store.acquire_next_runnable(active_target_keys=set(), gpu_busy=True)
    assert third is not None and third.id == j1.id

    # Now only j2 (shot_01, GPU) remains; blocked while gpu_busy=True
    assert store.acquire_next_runnable(active_target_keys=set(), gpu_busy=True) is None

    # Finish j4 and j1 -> j2 becomes runnable when GPU is free
    store.mark_finished(j4.id, "succeeded")
    store.mark_finished(j1.id, "succeeded")
    fourth = store.acquire_next_runnable(active_target_keys=set(), gpu_busy=False)
    assert fourth is not None and fourth.id == j2.id

    # Cancellation updates queued/running jobs cleanly
    assert store.cancel(j2.id) is True
    assert store.get(j2.id) is not None and store.get(j2.id).status == "canceled"  # type: ignore[union-attr]
    assert store.cancel(j1.id) is False


def test_agy_worker_mock_mode(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    worker = AgyWorker(cfg.paths.agy_cli_exe, Path(cfg.paths.cgi_studio_kit_root), mock_mode=True)
    logs: list[str] = []
    res = worker.run_prompt("Test prompt", project_root=tmp_path, log_cb=logs.append)
    assert res.succeeded is True
    assert res.exit_code == 0
    assert res.output_text == "MOCK_OK"
    assert res.conversation_id == "mock_conv_001"
    assert len(logs) == 1

    if cfg.paths.game_studio_kit_root:
        game_kit = Path(cfg.paths.game_studio_kit_root)
        w2 = AgyWorker(
            cfg.paths.agy_cli_exe,
            Path(cfg.paths.cgi_studio_kit_root),
            extra_dirs=[game_kit],
        )
        cmd = w2.build_command("Test prompt")
        add_dirs = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "--add-dir"]
        assert str(Path(cfg.paths.cgi_studio_kit_root)) in add_dirs
        if game_kit.exists():
            assert str(game_kit) in add_dirs


def test_api_health_and_tiers() -> None:
    cfg = load_studio_config(default_repo_root())
    client = TestClient(create_app(cfg))

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["status"] == "ok"
    assert body["milestone"] == "M0"
    assert body["tools"]["blender"]["available"] is True
    assert body["tools"]["cgi_studio_kit"]["available"] is True

    r_tiers = client.get("/api/config/tiers")
    assert r_tiers.status_code == 200
    tiers = r_tiers.json()
    assert set(tiers.keys()) >= {"blocking", "lookdev", "final_1080p", "final_4k"}
