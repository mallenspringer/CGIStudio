"""Automated verification for the 7-point CGIStudio refinement batch."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import default_repo_root, load_studio_config
from app.contracts import AnnotationPacket, ProjectSpec, ShotSpec, ShotSummary
from app.main import create_app
from app.services.annotation_service import build_director_annotation_prompt
from app.workers.blender_backend import assemble_project_mp4


def test_kit_workflow_doc_and_route_skill_exist() -> None:
    cfg = load_studio_config(default_repo_root())
    kit = Path(cfg.paths.cgi_studio_kit_root)
    doc = kit / "reference" / "engines" / "blender-vs-godot-workflow.md"
    skill = kit / "plugins" / "cgi-studio-kit" / "skills" / "cgi-route-engine" / "SKILL.md"
    assert doc.exists(), f"Missing living workflow doc: {doc}"
    assert "LIVING" in doc.read_text(encoding="utf-8").upper()
    assert skill.exists(), f"Missing cgi-route-engine skill: {skill}"


def test_new_project_presets_and_on_the_fly_settings(tmp_path: Path) -> None:
    with TestClient(create_app(projects_root=tmp_path / "projects", mock_agy=True)) as client:
        r_presets = client.get("/api/projects/presets")
        assert r_presets.status_code == 200
        presets = r_presets.json()
        assert {p["id"] for p in presets} >= {"cinematic_24", "animation_30", "realtime_60", "stopmotion_12"}

        r_create = client.post(
            "/api/projects",
            json={
                "title": "Train Heist",
                "concept_prompt": "A dusty western train heist at dusk.",
                "preset_id": "animation_30",
                "fps": 30,
                "scaffold_starter": True,
                "audio_channels_expanded": False,
                "start_agent_planning": False,
            },
        )
        assert r_create.status_code == 201
        proj = r_create.json()
        assert proj["project_id"] == "train-heist"
        assert proj["fps"] == 30
        assert proj["audio_channels_expanded"] is False
        assert len(proj["scenes"]) == 1
        assert len(proj["shots"]) == 1

        r_patch = client.patch(
            "/api/projects/train-heist/settings",
            json={"fps": 60, "audio_channels_expanded": True},
        )
        assert r_patch.status_code == 200
        updated = r_patch.json()
        assert updated["fps"] == 60
        assert updated["audio_channels_expanded"] is True


def test_shot_cut_trim_reorder_delete_and_transitions_crud(tmp_path: Path) -> None:
    with TestClient(create_app(projects_root=tmp_path / "projects", mock_agy=True)) as client:
        assert client.post(
            "/api/projects",
            json={"project_id": "edit-test", "title": "Edit Test", "fps": 24},
        ).status_code == 201

        scene = {"id": "scene_01", "name": "S1", "order": 1, "color": "#d97706", "shot_ids": []}
        assert client.put("/api/projects/edit-test/scenes", json=scene).status_code == 200

        shot_a = ShotSummary(
            id="shot_a",
            scene_id="scene_01",
            name="Shot A",
            order=1,
            duration_frames=96,
            script_path="shots/shot_a/render_shot_a.py",
            spec_path="shots/shot_a/shot.json",
        )
        spec_a = ShotSpec(shot_id="shot_a", scene_id="scene_01", description="A", duration_frames=96)
        assert client.put(
            "/api/projects/edit-test/shots",
            json={"shot": shot_a.model_dump(), "shot_spec": spec_a.model_dump()},
        ).status_code == 200

        # Cut shot_a at frame 48 -> shot_a (trim_out=48) + shot_a_XXXX (trim_in=48)
        r_cut = client.post("/api/projects/edit-test/shots/shot_a/cut", json={"at_frame": 48})
        assert r_cut.status_code == 200
        shots = sorted(r_cut.json()["shots"], key=lambda s: s["order"])
        assert len(shots) == 2
        assert shots[0]["trim_out_frames"] == 48
        assert shots[1]["trim_in_frames"] == 48
        second_id = shots[1]["id"]

        # Trim second shot further
        r_trim = client.patch(
            f"/api/projects/edit-test/shots/{second_id}/edit",
            json={"trim_out_frames": 12},
        )
        assert r_trim.status_code == 200
        s1 = next(s for s in r_trim.json()["shots"] if s["id"] == second_id)
        assert s1["trim_out_frames"] == 12

        # Add transition across shot_a -> second_id
        r_tr = client.put(
            "/api/projects/edit-test/transitions",
            json={
                "from_shot_id": "shot_a",
                "to_shot_id": second_id,
                "kind": "fade_black",
                "duration_frames": 12,
            },
        )
        assert r_tr.status_code == 200
        transitions = r_tr.json()["transitions"]
        assert len(transitions) == 1
        assert transitions[0]["kind"] == "fade_black"
        tr_id = transitions[0]["id"]

        # Verify prompt automatically carries adjacent transition & routing skill
        proj_obj = ProjectSpec.model_validate(r_tr.json())
        packet = AnnotationPacket(
            annotation_id="ann_tr_test",
            project_id="edit-test",
            target_kind="shot",
            scene_id="scene_01",
            shot_id="shot_a",
            instruction_text="Slow down the fade to black slightly.",
            created_at_utc="2026-12-27T15:00:00Z",
        )
        prompt = build_director_annotation_prompt(
            packet=packet,
            project_dir=tmp_path / "projects" / "edit-test",
            kit_root=Path(load_studio_config().paths.cgi_studio_kit_root),
            plugins=[],
            project=proj_obj,
        )
        assert "cgi-route-engine" in prompt
        assert "blender-vs-godot-workflow.md" in prompt
        assert "fade_black" in prompt

        # Reorder shots
        r_re = client.post(
            "/api/projects/edit-test/shots/reorder",
            json={"shot_ids": [second_id, "shot_a"]},
        )
        assert r_re.status_code == 200
        assert [s["id"] for s in sorted(r_re.json()["shots"], key=lambda s: s["order"])] == [second_id, "shot_a"]

        # Delete transition & shot
        assert client.delete(f"/api/projects/edit-test/transitions/{tr_id}").status_code == 200
        r_del = client.delete(f"/api/projects/edit-test/shots/{second_id}")
        assert r_del.status_code == 200
        assert [s["id"] for s in r_del.json()["shots"]] == ["shot_a"]


def test_export_mp4_with_xfade_transition_and_trim(tmp_path: Path) -> None:
    clip1 = tmp_path / "c1.mp4"
    clip2 = tmp_path / "c2.mp4"
    for idx, dst in enumerate((clip1, clip2)):
        color = "amber" if idx == 0 else "teal"
        if color == "amber":
            color = "orange"
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=320x180:r=24:d=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(dst),
        ]
        assert subprocess.run(cmd, capture_output=True).returncode == 0

    out_mp4 = tmp_path / "xfade_out.mp4"
    assemble_project_mp4(
        [clip1, clip2],
        out_mp4,
        width=320,
        height=180,
        fps=24,
        shot_trims=[(4, 4), (0, 4)],
        transitions=[(0, "crossfade", 0.5)],
    )
    assert out_mp4.exists()
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out_mp4)],
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0
    info = json.loads(probe.stdout)
    v_streams = [s for s in info["streams"] if s["codec_type"] == "video"]
    assert len(v_streams) == 1 and v_streams[0]["codec_name"] == "h264"
    assert float(info["format"]["duration"]) > 2.5


def test_import_model_into_project_and_folder(tmp_path: Path) -> None:
    cfg = load_studio_config(default_repo_root())
    # Create a tiny valid .obj cube file to import headlessly via Blender 5.2
    obj_file = tmp_path / "tiny_cube.obj"
    obj_file.write_text(
        "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
        "v 0 0 1\nv 1 0 1\nv 1 1 1\nv 0 1 1\n"
        "f 1 2 3 4\nf 5 6 7 8\nf 1 2 6 5\nf 3 4 8 7\nf 1 4 8 5\nf 2 3 7 6\n",
        encoding="utf-8",
    )

    with TestClient(create_app(cfg, projects_root=tmp_path / "projects", mock_agy=True)) as client:
        r_proj = client.post(
            "/api/projects/import-model",
            files={"file": ("tiny_cube.obj", obj_file.read_bytes(), "text/plain")},
            data={"title": "Imported Cube", "fps": "24"},
        )
        assert r_proj.status_code == 201, r_proj.text
        proj = r_proj.json()
        assert len(proj["assets"]) == 1
        asset = proj["assets"][0]
        assert asset["source_kind"] == "imported"
        pdir = tmp_path / "projects" / proj["project_id"]
        assert (pdir / asset["blend_path"]).exists()
        assert (pdir / asset["glb_path"]).exists()

        # Import from folder containing the .obj
        folder = tmp_path / "human_folder"
        folder.mkdir()
        (folder / "prop_box.obj").write_bytes(obj_file.read_bytes())
        r_folder = client.post(
            "/api/projects/import-folder",
            json={"folder_path": str(folder), "title": "Folder Import", "fps": 24},
        )
        assert r_folder.status_code == 201, r_folder.text
        fproj = r_folder.json()
        assert len(fproj["assets"]) == 1
        assert fproj["assets"][0]["id"] == "prop_box"
