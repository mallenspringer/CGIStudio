"""Local whisper.cpp voice note transcription service (M6)."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


INSTALL_HINT = "Run tools/install_whisper.ps1 to install local whisper.cpp + ggml-base.en.bin"


@dataclass
class VoiceTranscriptionResult:
    succeeded: bool
    available: bool
    transcript: str
    engine: str
    error: str | None = None


def resolve_whisper_paths(
    whisper_cli_exe: str,
    whisper_model_path: str,
    repo_root: Path,
) -> tuple[str | None, Path | None]:
    """Resolve whisper.cpp executable and ggml model paths safely."""
    resolved_cli: str | None = None
    cli_candidate = Path(whisper_cli_exe)
    if cli_candidate.is_absolute():
        if cli_candidate.exists():
            resolved_cli = str(cli_candidate)
    else:
        rel = repo_root / cli_candidate
        bundled = repo_root / "tools" / "whisper" / "whisper-cli.exe"
        if rel.exists():
            resolved_cli = str(rel)
        elif bundled.exists():
            resolved_cli = str(bundled)
        else:
            found = shutil.which(whisper_cli_exe)
            if found:
                resolved_cli = found

    resolved_model: Path | None = None
    model_candidate = Path(whisper_model_path)
    if model_candidate.is_absolute():
        if model_candidate.exists():
            resolved_model = model_candidate
    else:
        rel_model = repo_root / model_candidate
        if rel_model.exists():
            resolved_model = rel_model

    return resolved_cli, resolved_model


def get_voice_status(
    whisper_cli_exe: str,
    whisper_model_path: str,
    repo_root: Path,
) -> dict[str, Any]:
    resolved_cli, resolved_model = resolve_whisper_paths(whisper_cli_exe, whisper_model_path, repo_root)
    cli_ok = resolved_cli is not None
    model_ok = resolved_model is not None
    return {
        "available": cli_ok and model_ok,
        "whisper_cli_path": resolved_cli or whisper_cli_exe,
        "whisper_cli_available": cli_ok,
        "whisper_model_path": str(resolved_model) if resolved_model is not None else whisper_model_path,
        "whisper_model_available": model_ok,
        "install_hint": INSTALL_HINT,
    }


def transcribe_audio_file(
    audio_path: Path,
    whisper_cli_exe: str,
    whisper_model_path: str,
    repo_root: Path,
    ffmpeg_exe: str = "ffmpeg",
    mock_mode: bool = False,
) -> VoiceTranscriptionResult:
    """Convert audio_path to 16 kHz mono WAV and transcribe locally via whisper.cpp CLI."""
    if not audio_path.exists():
        return VoiceTranscriptionResult(
            succeeded=False,
            available=False,
            transcript="",
            engine="whisper.cpp",
            error=f"Audio file not found: {audio_path}",
        )

    wav_16k = audio_path.with_name(f"{audio_path.stem}_16k.wav")
    out_prefix = audio_path.with_name(f"{audio_path.stem}_whisper")
    out_txt = out_prefix.with_suffix(".txt")

    try:
        # Convert input (.webm, .wav, .mp3, .ogg) to 16 kHz mono s16le WAV
        conv_cmd = [
            ffmpeg_exe,
            "-y",
            "-i",
            str(audio_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(wav_16k),
        ]
        conv = subprocess.run(conv_cmd, shell=False, capture_output=True, text=True)
        if conv.returncode != 0 or not wav_16k.exists():
            return VoiceTranscriptionResult(
                succeeded=False,
                available=False,
                transcript="",
                engine="ffmpeg",
                error=f"ffmpeg failed converting voice audio ({conv.returncode}): {conv.stderr.strip()}",
            )

        if mock_mode or os.environ.get("CGISTUDIO_MOCK_WHISPER") == "1":
            return VoiceTranscriptionResult(
                succeeded=True,
                available=True,
                transcript="Mock director voice note.",
                engine="mock",
            )

        resolved_cli, resolved_model = resolve_whisper_paths(whisper_cli_exe, whisper_model_path, repo_root)
        if resolved_cli is None or resolved_model is None:
            return VoiceTranscriptionResult(
                succeeded=False,
                available=False,
                transcript="",
                engine="whisper.cpp",
                error=f"Local whisper.cpp CLI or ggml model not installed. {INSTALL_HINT}.",
            )

        cmd = [
            resolved_cli,
            "-m",
            str(resolved_model),
            "-f",
            str(wav_16k),
            "-otxt",
            "-of",
            str(out_prefix),
            "--no-timestamps",
        ]
        proc = subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            return VoiceTranscriptionResult(
                succeeded=False,
                available=True,
                transcript="",
                engine="whisper.cpp",
                error=f"whisper-cli exited with code {proc.returncode}: {proc.stderr.strip()}",
            )

        transcript = out_txt.read_text(encoding="utf-8", errors="replace").strip() if out_txt.exists() else proc.stdout.strip()
        return VoiceTranscriptionResult(
            succeeded=True,
            available=True,
            transcript=transcript,
            engine="whisper.cpp",
        )
    except subprocess.TimeoutExpired:
        return VoiceTranscriptionResult(
            succeeded=False,
            available=True,
            transcript="",
            engine="whisper.cpp",
            error="whisper-cli timed out after 60s.",
        )
    finally:
        for tmp in (wav_16k, out_txt):
            if tmp.exists():
                tmp.unlink(missing_ok=True)
