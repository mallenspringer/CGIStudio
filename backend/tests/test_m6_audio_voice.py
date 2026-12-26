"""M6 tests: DSP audio analysis, track CRUD, beat-context injection, voice transcription, and audio-muxed MP4 export."""

from __future__ import annotations

import json
import subprocess
import time
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.config import load_studio_config
from app.contracts import AudioAnalysis, ShotSpec, ShotSummary
from app.main import create_app
from app.services.annotation_service import build_director_annotation_prompt
from app.services.audio_service import analyze_audio_wav
from app.workers.blender_backend import assemble_project_mp4


def _make_click_track_wav(path: Path, bpm: float = 120.0, duration_sec: float = 4.0, sr: int = 44100) -> Path:
    n = int(round(duration_sec * sr))
    sig = np.zeros(n, dtype=np.float32)
    period = 60.0 / bpm
    idx = 0
    while True:
        t0 = idx * period
        if t0 >= duration_sec:
            break
        start = int(round(t0 * sr))
        is_down = (idx % 4) == 0
        length = min(int(0.12 * sr), n - start)
        if length > 0:
            t = np.arange(length, dtype=np.float32) / float(sr)
            freq = 65.0 if is_down else 110.0
            amp = 0.9 if is_down else 0.6
            sig[start : start + length] += amp * np.sin(2.0 * np.pi * freq * t) * np.exp(-t * 25.0)
            # Add sharp transient click
            click_len = min(int(0.015 * sr), length)
            sig[start : start + click_len] += 0.45 * np.sin(2.0 * np.pi * 1600.0 * t[:click_len]) * np.exp(-t[:click_len] * 180.0)
        idx += 1

    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig = sig / peak * 0.88
    pcm = np.clip(sig * 32767.0, -32768.0, 32767.0).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).ravel()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())
    return path


def _wait_for_job(client: TestClient, project_id: str, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/projects/{project_id}/jobs/{job_id}")
        assert r.status_code == 200
        job = r.json()
        if job["status"] in ("succeeded", "failed", "canceled"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_dsp_audio_analysis_120bpm(tmp_path: Path) -> None:
    wav_path = _make_click_track_wav(tmp_path / "click120.wav", bpm=120.0, duration_sec=4.0)
    out_json = tmp_path / "click120.analysis.json"
    analysis = analyze_audio_wav(wav_path, track_id="click120", out_json_path=out_json, fps=24)

    assert out_json.exists()
    loaded = AudioAnalysis.model_validate_json(out_json.read_text(encoding="utf-8"))
    assert 115.0 <= loaded.bpm <= 125.0, f"Expected ~120 BPM, got {loaded.bpm}"
    assert len(loaded.beats_sec) >= 6
    assert len(loaded.downbeats_sec) >= 1
    assert len(loaded.onsets_sec) >= 6
    assert len(loaded.waveform_peaks) >= 350
    assert len(loaded.energy_curve_24fps.rms) >= 90
    assert loaded.track_id == analysis.track_id


def test_audio_upload_job_and_beat_context_injection(tmp_path: Path) -> None:
    projects_root = tmp_path / "projects"
    app = create_app(projects_root=projects_root, mock_agy=True)
    with TestClient(app) as client:
        r = client.post("/api/projects", json={"project_id": "audio-test", "title": "Audio Test"})
        assert r.status_code == 201

        shot_summary = ShotSummary(
            id="shot_01",
            scene_id="scene_01",
            name="Shot 01",
            order=1,
            duration_frames=48,
            script_path="shots/shot_01/render_shot_01.py",
            spec_path="shots/shot_01/shot.json",
        )
        shot_spec = ShotSpec(
            shot_id="shot_01",
            scene_id="scene_01",
            description="Test shot",
            duration_frames=48,
        )
        assert client.put(
            "/api/projects/audio-test/shots",
            json={"shot": shot_summary.model_dump(), "shot_spec": shot_spec.model_dump()},
        ).status_code == 200

        # Provide a clean PNG frame so shot annotation doesn't need Blender
        frame_dir = projects_root / "audio-test" / "shots" / "shot_01" / "frames" / "blocking"
        frame_dir.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (20, 20, 20)).save(frame_dir / "frame_0013.png")

        wav_path = _make_click_track_wav(tmp_path / "upload120.wav", bpm=120.0, duration_sec=4.0)
        up = client.post(
            "/api/projects/audio-test/audio/upload",
            files={"file": ("upload120.wav", wav_path.read_bytes(), "audio/wav")},
            data={"name": "Click 120"},
        )
        assert up.status_code == 202
        track_id = up.json()["track"]["id"]
        job_id = up.json()["job"]["id"]
        done = _wait_for_job(client, "audio-test", job_id)
        assert done["status"] == "succeeded", done

        ar = client.get(f"/api/projects/audio-test/audio/{track_id}/analysis")
        assert ar.status_code == 200
        analysis = AudioAnalysis.model_validate(ar.json())
        assert 115.0 <= analysis.bpm <= 125.0

        ann_res = client.post(
            "/api/projects/audio-test/annotations",
            json={
                "shot_id": "shot_01",
                "scene_id": "scene_01",
                "frame_in_shot": 12,
                "timecode_in_shot_sec": 0.5,
                "global_timecode_sec": 0.5,
                "instruction_text": "Cut lantern flicker on the beat",
                "voice_transcript": "Make it punch on beat two",
                "auto_render": False,
            },
        )
        assert ann_res.status_code == 202
        packet_data = ann_res.json()["annotation"]
        beat_ctx = packet_data["audio_beat_context"]
        assert beat_ctx is not None
        assert 115.0 <= beat_ctx["bpm"] <= 125.0
        assert "nearest_beat_frame_in_shot" in beat_ctx
        assert isinstance(beat_ctx["beats_in_shot"], list) and len(beat_ctx["beats_in_shot"]) >= 1

        from app.contracts import AnnotationPacket

        packet = AnnotationPacket.model_validate(packet_data)
        prompt = build_director_annotation_prompt(
            packet=packet,
            project_dir=projects_root / "audio-test",
            kit_root=Path(load_studio_config().paths.cgi_studio_kit_root),
            plugins=[],
        )
        assert "Audio & Beat-Sync Context:" in prompt
        assert "Make it punch on beat two" in prompt


def test_demo_beat_and_track_crud(tmp_path: Path) -> None:
    app = create_app(projects_root=tmp_path / "projects", mock_agy=True)
    with TestClient(app) as client:
        assert client.post("/api/projects", json={"project_id": "crud-audio", "title": "CRUD Audio"}).status_code == 201
        gen = client.post("/api/projects/crud-audio/audio/demo-beat")
        assert gen.status_code == 202
        tid = gen.json()["track"]["id"]
        job_id = gen.json()["job"]["id"]
        done = _wait_for_job(client, "crud-audio", job_id)
        assert done["status"] == "succeeded", done

        patched = client.patch(
            f"/api/projects/crud-audio/audio/{tid}",
            json={"muted": True, "volume": 0.6},
        )
        assert patched.status_code == 200
        assert patched.json()["muted"] is True
        assert abs(patched.json()["volume"] - 0.6) < 1e-6

        deleted = client.delete(f"/api/projects/crud-audio/audio/{tid}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True

        proj = client.get("/api/projects/crud-audio").json()
        assert proj["audio_tracks"] == []


def test_voice_transcription_mock_and_missing_binary(tmp_path: Path) -> None:
    wav_path = _make_click_track_wav(tmp_path / "voice.wav", bpm=100.0, duration_sec=1.0)

    # 1. Mock mode succeeds cleanly and saves voice_rel_path
    app_mock = create_app(projects_root=tmp_path / "p_mock", mock_agy=True)
    with TestClient(app_mock) as client:
        assert client.post("/api/projects", json={"project_id": "voice-test", "title": "Voice Test"}).status_code == 201
        res = client.post(
            "/api/projects/voice-test/voice/transcribe",
            files={"file": ("note.wav", wav_path.read_bytes(), "audio/wav")},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["succeeded"] is True
        assert body["available"] is True
        assert body["transcript"] == "Mock director voice note."
        assert body["voice_rel_path"].endswith(".wav")

    # 2. Missing whisper binary returns graceful available=False without 500
    cfg = load_studio_config().model_copy(deep=True)
    cfg.paths.whisper_cli_exe = str(tmp_path / "does-not-exist-whisper-cli.exe")
    cfg.paths.whisper_model_path = str(tmp_path / "missing-model.bin")
    app_real = create_app(config=cfg, projects_root=tmp_path / "p_real", mock_agy=False)
    with TestClient(app_real) as client:
        assert client.post("/api/projects", json={"project_id": "voice-miss", "title": "Voice Miss"}).status_code == 201
        status_r = client.get("/api/voice/status")
        assert status_r.status_code == 200
        assert status_r.json()["available"] is False

        res = client.post(
            "/api/projects/voice-miss/voice/transcribe",
            files={"file": ("note.wav", wav_path.read_bytes(), "audio/wav")},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["available"] is False
        assert body["succeeded"] is False


def test_export_mp4_muxes_active_audio_track(tmp_path: Path) -> None:
    clip1 = tmp_path / "clip1.mp4"
    clip2 = tmp_path / "clip2.mp4"
    for idx, dst in enumerate((clip1, clip2)):
        color = "red" if idx == 0 else "blue"
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=320x180:r=24:d=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(dst),
        ]
        assert subprocess.run(cmd, capture_output=True).returncode == 0

    wav = _make_click_track_wav(tmp_path / "score.wav", bpm=120.0, duration_sec=2.5)
    out_mp4 = tmp_path / "muxed.mp4"
    assemble_project_mp4(
        [clip1, clip2],
        out_mp4,
        width=320,
        height=180,
        fps=24,
        audio_tracks=[(wav, 0.0, 0.9)],
    )
    assert out_mp4.exists()

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out_mp4)],
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0
    info = json.loads(probe.stdout)
    streams = info["streams"]
    video_streams = [s for s in streams if s["codec_type"] == "video"]
    audio_streams = [s for s in streams if s["codec_type"] == "audio"]
    assert len(video_streams) == 1 and video_streams[0]["codec_name"] == "h264"
    assert len(audio_streams) == 1 and audio_streams[0]["codec_name"] == "aac"
    assert float(info["format"]["duration"]) > 1.5
