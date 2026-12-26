"""Offline audio import, NumPy DSP beat/onset/waveform analysis, and beat-context helpers (M6)."""

from __future__ import annotations

import math
import re
import subprocess
import uuid
import wave
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ..contracts import AudioAnalysis, AudioEnergyCurve, AudioTrackRef, ProjectSpec


def sanitize_track_id(name: str) -> str:
    stem = Path(name).stem.lower()
    slug = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")
    if not slug:
        slug = "track"
    slug = slug[:32].rstrip("_")
    return f"{slug}_{uuid.uuid4().hex[:4]}"


def _wav_duration_and_sr(wav_path: Path) -> tuple[float, int]:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nframes = wf.getnframes()
        return (nframes / float(sr)) if sr > 0 else 0.0, sr


def import_audio_bytes(
    project_dir: Path,
    data: bytes,
    original_filename: str,
    name: str | None = None,
    track_id: str | None = None,
    ffmpeg_exe: str = "ffmpeg",
) -> AudioTrackRef:
    """Persist uploaded audio bytes normalized to 44.1 kHz stereo 16-bit PCM WAV."""
    audio_dir = project_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    tid = track_id or sanitize_track_id(original_filename or name or "track")
    display_name = (name or Path(original_filename or tid).stem).strip() or tid
    suffix = Path(original_filename or ".wav").suffix.lower() or ".wav"

    tmp_in = audio_dir / f".upload_{tid}_{uuid.uuid4().hex[:6]}{suffix}"
    out_wav = audio_dir / f"{tid}.wav"
    try:
        tmp_in.write_bytes(data)
        cmd = [
            ffmpeg_exe,
            "-y",
            "-i",
            str(tmp_in),
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ]
        proc = subprocess.run(cmd, shell=False, capture_output=True, text=True)
        if proc.returncode != 0 or not out_wav.exists():
            raise RuntimeError(
                f"ffmpeg failed to decode/convert audio '{original_filename}' ({proc.returncode}): "
                f"{proc.stderr.strip()}"
            )
    finally:
        if tmp_in.exists():
            tmp_in.unlink(missing_ok=True)

    duration_sec, _sr = _wav_duration_and_sr(out_wav)
    return AudioTrackRef(
        id=tid,
        name=display_name,
        wav_path=f"audio/{tid}.wav",
        duration_sec=round(duration_sec, 4),
    )


def _moving_mean_std(x: np.ndarray, window: int) -> tuple[np.ndarray, np.ndarray]:
    if len(x) == 0:
        return x, x
    w = max(3, int(window))
    if w % 2 == 0:
        w += 1
    pad = w // 2
    padded = np.pad(x, (pad, pad), mode="edge")
    kernel = np.ones(w, dtype=np.float32) / float(w)
    mean = np.convolve(padded, kernel, mode="valid")
    sq_mean = np.convolve(padded * padded, kernel, mode="valid")
    var = np.maximum(0.0, sq_mean - mean * mean)
    return mean, np.sqrt(var)


def _normalize_curve(values: list[float]) -> list[float]:
    if not values:
        return []
    peak = max(values)
    if peak <= 1e-8:
        return [0.0 for _ in values]
    return [round(max(0.0, min(1.0, v / peak)), 4) for v in values]


def analyze_audio_wav(
    wav_path: Path,
    track_id: str,
    out_json_path: Path,
    fps: int = 24,
    ffmpeg_exe: str = "ffmpeg",
    progress_cb: Callable[[float, str], None] | None = None,
) -> AudioAnalysis:
    """Decode mono 22050 Hz PCM via ffmpeg and extract waveform, energy curves, onsets, BPM, and beats."""
    if progress_cb:
        progress_cb(0.1, f"Decoding PCM from {wav_path.name}...")

    native_dur = 0.0
    native_sr = 44100
    try:
        native_dur, native_sr = _wav_duration_and_sr(wav_path)
    except Exception:
        pass

    analysis_sr = 22050
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(wav_path),
        "-ac",
        "1",
        "-ar",
        str(analysis_sr),
        "-f",
        "s16le",
        "-",
    ]
    proc = subprocess.run(cmd, shell=False, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg PCM decode failed ({proc.returncode}): {proc.stderr.decode('utf-8', errors='replace').strip()}"
        )

    raw_pcm = proc.stdout
    samples = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    duration_sec = native_dur if native_dur > 0 else (len(samples) / float(analysis_sr))
    if len(samples) == 0:
        analysis = AudioAnalysis(
            track_id=track_id,
            duration_sec=0.0,
            sample_rate=native_sr,
            bpm=120.0,
        )
        out_json_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_json_path.with_suffix(".json.tmp")
        tmp.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(out_json_path)
        return analysis

    if progress_cb:
        progress_cb(0.35, "Computing waveform peaks and 24fps energy bands...")

    # Waveform peaks (~100 peaks/sec)
    peak_hop = max(1, analysis_sr // 100)
    n_peaks = max(1, int(math.ceil(len(samples) / float(peak_hop))))
    peaks_raw: list[float] = []
    for i in range(n_peaks):
        chunk = samples[i * peak_hop : min(len(samples), (i + 1) * peak_hop)]
        peaks_raw.append(float(np.max(np.abs(chunk))) if len(chunk) else 0.0)
    waveform_peaks = _normalize_curve(peaks_raw)

    # 24fps (or project fps) RMS / bass / mid / high energy curves
    n_frames = max(1, int(math.ceil(duration_sec * fps)))
    frame_hop = analysis_sr / float(max(1, fps))
    energy_fft_len = max(1024, int(2 ** math.ceil(math.log2(max(frame_hop, 512.0)))))
    energy_win = np.hanning(energy_fft_len).astype(np.float32)
    energy_freqs = np.fft.rfftfreq(energy_fft_len, d=1.0 / analysis_sr)
    bass_mask = (energy_freqs >= 20.0) & (energy_freqs < 250.0)
    mid_mask = (energy_freqs >= 250.0) & (energy_freqs < 2500.0)
    high_mask = (energy_freqs >= 2500.0) & (energy_freqs <= 10000.0)

    rms_raw: list[float] = []
    bass_raw: list[float] = []
    mid_raw: list[float] = []
    high_raw: list[float] = []
    for f_idx in range(n_frames):
        center = int(round((f_idx + 0.5) * frame_hop))
        r_start = max(0, center - int(frame_hop * 0.5))
        r_end = min(len(samples), r_start + max(1, int(round(frame_hop))))
        r_chunk = samples[r_start:r_end]
        rms_raw.append(float(np.sqrt(np.mean(r_chunk * r_chunk))) if len(r_chunk) else 0.0)

        w_start = center - energy_fft_len // 2
        w_end = w_start + energy_fft_len
        win_buf = np.zeros(energy_fft_len, dtype=np.float32)
        src_start = max(0, w_start)
        src_end = min(len(samples), w_end)
        if src_end > src_start:
            dst_start = src_start - w_start
            win_buf[dst_start : dst_start + (src_end - src_start)] = samples[src_start:src_end]
        mag = np.abs(np.fft.rfft(win_buf * energy_win))
        bass_raw.append(float(np.mean(mag[bass_mask])) if np.any(bass_mask) else 0.0)
        mid_raw.append(float(np.mean(mag[mid_mask])) if np.any(mid_mask) else 0.0)
        high_raw.append(float(np.mean(mag[high_mask])) if np.any(high_mask) else 0.0)

    energy_curve = AudioEnergyCurve(
        rms=_normalize_curve(rms_raw),
        bass=_normalize_curve(bass_raw),
        mid=_normalize_curve(mid_raw),
        high=_normalize_curve(high_raw),
    )

    if progress_cb:
        progress_cb(0.65, "Detecting spectral flux onsets and tempo...")

    # STFT onset strength envelope (half-wave rectified spectral flux)
    n_fft = 1024
    hop = 256
    env_fps = analysis_sr / float(hop)
    if len(samples) < n_fft:
        padded_samples = np.pad(samples, (0, n_fft - len(samples)), mode="constant")
    else:
        padded_samples = samples
    n_stft = 1 + (len(padded_samples) - n_fft) // hop
    hann = np.hanning(n_fft).astype(np.float32)

    if n_stft >= 2:
        idx = np.arange(n_fft)[None, :] + (np.arange(n_stft) * hop)[:, None]
        frames = padded_samples[idx] * hann[None, :]
        mags = np.abs(np.fft.rfft(frames, axis=1))
        diff = np.maximum(0.0, np.diff(mags, axis=0))
        flux = np.zeros(n_stft, dtype=np.float32)
        flux[1:] = np.sum(diff, axis=1)
    else:
        flux = np.zeros(max(1, n_stft), dtype=np.float32)

    max_flux = float(np.max(flux)) if len(flux) else 0.0
    onsets_sec: list[float] = []
    onset_strengths: dict[float, float] = {}
    if max_flux > 1e-6 and len(flux) >= 3:
        win_len = max(5, int(round(0.4 * env_fps)))
        m_mean, m_std = _moving_mean_std(flux, win_len)
        thresh = np.maximum(m_mean + 1.15 * m_std, 0.08 * max_flux)
        min_sep = max(1, int(round(0.08 * env_fps)))
        last_idx = -min_sep
        for t in range(1, len(flux) - 1):
            if flux[t] > thresh[t] and flux[t] >= flux[t - 1] and flux[t] >= flux[t + 1]:
                if t - last_idx >= min_sep:
                    sec = round(t / env_fps, 4)
                    if 0.0 <= sec <= duration_sec:
                        onsets_sec.append(sec)
                        onset_strengths[sec] = float(flux[t])
                    last_idx = t
                elif onsets_sec and float(flux[t]) > onset_strengths.get(onsets_sec[-1], 0.0):
                    sec = round(t / env_fps, 4)
                    onset_strengths.pop(onsets_sec[-1], None)
                    onsets_sec[-1] = sec
                    onset_strengths[sec] = float(flux[t])
                    last_idx = t

    if progress_cb:
        progress_cb(0.85, "Estimating BPM, beat grid, and downbeats...")

    bpm = 120.0
    beats_sec: list[float] = []
    downbeats_sec: list[float] = []

    if max_flux > 1e-6 and len(flux) >= 16:
        flux_centered = flux - float(np.mean(flux))
        flux_pos = np.maximum(0.0, flux_centered)
        # FFT-accelerated autocorrelation
        ac_len = int(2 ** math.ceil(math.log2(len(flux_pos) * 2)))
        spec = np.fft.rfft(flux_pos, n=ac_len)
        ac = np.fft.irfft(spec * np.conj(spec), n=ac_len)[: len(flux_pos)]

        lag_min = max(1, int(round((60.0 / 180.0) * env_fps)))
        lag_max = min(len(ac) - 1, int(round((60.0 / 60.0) * env_fps)))
        if lag_max > lag_min:
            best_lag = lag_min
            best_score = -1.0
            for lag in range(lag_min, lag_max + 1):
                cand_bpm = 60.0 * env_fps / float(lag)
                prior = 0.85 + 0.15 * math.exp(-0.5 * ((cand_bpm - 115.0) / 45.0) ** 2)
                score = float(ac[lag]) * prior
                if score > best_score:
                    best_score = score
                    best_lag = lag
            # Parabolic refinement around best_lag
            refined_lag = float(best_lag)
            if lag_min < best_lag < lag_max:
                y0, y1, y2 = float(ac[best_lag - 1]), float(ac[best_lag]), float(ac[best_lag + 1])
                denom = y0 - 2.0 * y1 + y2
                if abs(denom) > 1e-9:
                    delta = max(-0.5, min(0.5, 0.5 * (y0 - y2) / denom))
                    refined_lag = best_lag + delta
            bpm = round(max(60.0, min(180.0, 60.0 * env_fps / refined_lag)), 2)

        period_sec = 60.0 / bpm
        period_env = period_sec * env_fps
        # Find best phase phi maximizing flux + bass energy along the beat grid
        bass_arr = np.array(energy_curve.bass, dtype=np.float32) if energy_curve.bass else np.zeros(1, dtype=np.float32)
        n_phase_steps = max(8, int(round(period_env)))
        best_phase_sec = 0.0
        best_phase_score = -1.0
        for step in range(n_phase_steps):
            phi_sec = (step / float(n_phase_steps)) * period_sec
            score = 0.0
            k = 0
            while True:
                t_sec = phi_sec + k * period_sec
                if t_sec > duration_sec:
                    break
                e_idx = int(round(t_sec * env_fps))
                if 0 <= e_idx < len(flux):
                    score += float(flux[e_idx])
                b_idx = int(round(t_sec * fps))
                if 0 <= b_idx < len(bass_arr):
                    score += 0.25 * max_flux * float(bass_arr[b_idx])
                k += 1
            if score > best_phase_score:
                best_phase_score = score
                best_phase_sec = phi_sec

        # Generate beats and snap within ±35ms to strongest nearby onset
        raw_beats: list[float] = []
        k = 0
        while True:
            t_sec = best_phase_sec + k * period_sec
            if t_sec > duration_sec + 1e-6:
                break
            snapped = t_sec
            best_onset_val = -1.0
            for o_sec in onsets_sec:
                if abs(o_sec - t_sec) <= 0.035:
                    val = onset_strengths.get(o_sec, 0.0)
                    if val > best_onset_val:
                        best_onset_val = val
                        snapped = o_sec
            clamped = round(max(0.0, min(duration_sec, snapped)), 4)
            if not raw_beats or abs(clamped - raw_beats[-1]) > 0.05:
                raw_beats.append(clamped)
            k += 1
        beats_sec = sorted(set(raw_beats))

        # Select downbeats (every 4th beat) maximizing mean bass + onset strength
        if beats_sec:
            best_offset = 0
            best_bar_score = -1.0
            for offset in range(min(4, len(beats_sec))):
                bar_beats = beats_sec[offset::4]
                if not bar_beats:
                    continue
                bar_scores: list[float] = []
                for bt in bar_beats:
                    e_idx = min(len(flux) - 1, max(0, int(round(bt * env_fps))))
                    b_idx = min(len(bass_arr) - 1, max(0, int(round(bt * fps))))
                    f_norm = float(flux[e_idx]) / max_flux if max_flux > 0 else 0.0
                    bar_scores.append(f_norm + float(bass_arr[b_idx]))
                mean_score = sum(bar_scores) / float(len(bar_scores))
                if mean_score > best_bar_score:
                    best_bar_score = mean_score
                    best_offset = offset
            downbeats_sec = beats_sec[best_offset::4]

    analysis = AudioAnalysis(
        track_id=track_id,
        duration_sec=round(duration_sec, 4),
        sample_rate=native_sr,
        bpm=bpm,
        beats_sec=beats_sec,
        downbeats_sec=downbeats_sec,
        onsets_sec=onsets_sec,
        waveform_peaks=waveform_peaks,
        energy_curve_24fps=energy_curve,
    )
    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_json_path.with_suffix(".json.tmp")
    tmp.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(out_json_path)

    if progress_cb:
        progress_cb(1.0, f"Audio analysis complete: {bpm:.1f} BPM, {len(beats_sec)} beats, {len(onsets_sec)} onsets.")
    return analysis


def build_audio_beat_context(
    project_dir: Path,
    project: ProjectSpec,
    global_timecode_sec: float,
    shot_start_sec: float,
    shot_duration_sec: float,
    fps: int = 24,
) -> dict[str, Any] | None:
    """Build structured beat-sync context from the first active analyzed audio track."""
    track = None
    analysis_file: Path | None = None
    for t in project.audio_tracks:
        if t.muted or not t.analysis_path:
            continue
        candidate = project_dir / t.analysis_path
        if candidate.exists():
            track = t
            analysis_file = candidate
            break
    if track is None or analysis_file is None:
        return None

    try:
        analysis = AudioAnalysis.model_validate_json(analysis_file.read_text(encoding="utf-8"))
    except Exception:
        return None

    offset = float(track.offset_sec or 0.0)
    downbeat_set = {round(b + offset, 3) for b in analysis.downbeats_sec}
    timeline_beats = [b + offset for b in analysis.beats_sec]
    timeline_onsets = [o + offset for o in analysis.onsets_sec]

    nearest_beat_sec: float | None = None
    nearest_beat_frame_in_shot: int | None = None
    distance_to_nearest_beat_sec: float | None = None
    if timeline_beats:
        nearest_beat_sec = min(timeline_beats, key=lambda b: abs(b - global_timecode_sec))
        distance_to_nearest_beat_sec = round(global_timecode_sec - nearest_beat_sec, 4)
        nearest_beat_frame_in_shot = int(round((nearest_beat_sec - shot_start_sec) * fps))

    shot_end_sec = shot_start_sec + shot_duration_sec
    beats_in_shot: list[dict[str, Any]] = []
    for tb in timeline_beats:
        if shot_start_sec - 1e-4 <= tb <= shot_end_sec + 1e-4:
            shot_sec = max(0.0, tb - shot_start_sec)
            beats_in_shot.append(
                {
                    "global_sec": round(tb, 4),
                    "shot_sec": round(shot_sec, 4),
                    "frame_in_shot": int(round(shot_sec * fps)),
                    "is_downbeat": round(tb, 3) in downbeat_set,
                }
            )

    onsets_in_shot_frames = sorted(
        {
            int(round(max(0.0, to - shot_start_sec) * fps))
            for to in timeline_onsets
            if shot_start_sec - 1e-4 <= to <= shot_end_sec + 1e-4
        }
    )

    curve = analysis.energy_curve_24fps
    e_idx = int(round((global_timecode_sec - offset) * fps))

    def _sample(arr: list[float]) -> float:
        if not arr:
            return 0.0
        return float(arr[max(0, min(len(arr) - 1, e_idx))])

    return {
        "track_id": track.id,
        "track_name": track.name,
        "analysis_path": track.analysis_path,
        "bpm": analysis.bpm,
        "duration_sec": analysis.duration_sec,
        "offset_sec": offset,
        "nearest_beat_sec": round(nearest_beat_sec, 4) if nearest_beat_sec is not None else None,
        "nearest_beat_frame_in_shot": nearest_beat_frame_in_shot,
        "distance_to_nearest_beat_sec": distance_to_nearest_beat_sec,
        "beats_in_shot": beats_in_shot,
        "onsets_in_shot_frames": onsets_in_shot_frames,
        "energy_at_frame": {
            "rms": _sample(curve.rms),
            "bass": _sample(curve.bass),
            "mid": _sample(curve.mid),
            "high": _sample(curve.high),
        },
    }


def generate_demo_western_beat_wav(
    out_wav: Path,
    duration_sec: float = 18.0,
    bpm: float = 96.0,
    sample_rate: int = 44100,
) -> Path:
    """Synthesize a deterministic moody Western saloon beat (kick, rim/woodblock, low bass) as stereo WAV."""
    n_samples = max(1, int(round(duration_sec * sample_rate)))
    signal = np.zeros(n_samples, dtype=np.float32)

    beat_period = 60.0 / float(bpm)
    bass_notes_hz = [82.41, 82.41, 110.0, 98.0]  # E2, E2, A2, G2 (dusty western progression)

    beat_idx = 0
    while True:
        t0 = beat_idx * beat_period
        if t0 >= duration_sec:
            break
        start = int(round(t0 * sample_rate))
        is_downbeat = (beat_idx % 4) == 0

        # Kick thump on every beat (stronger on downbeat)
        kick_len = min(int(0.28 * sample_rate), n_samples - start)
        if kick_len > 0:
            tk = np.arange(kick_len, dtype=np.float32) / float(sample_rate)
            pitch_env = 48.0 + (95.0 if is_downbeat else 72.0) * np.exp(-tk * 26.0)
            phase = 2.0 * np.pi * np.cumsum(pitch_env) / float(sample_rate)
            amp = (0.72 if is_downbeat else 0.50) * np.exp(-tk * 11.5)
            signal[start : start + kick_len] += amp * np.sin(phase)

        # Moody plucked low bass on beat 1 (and subtle pickup on beat 3)
        if (beat_idx % 4) in (0, 2):
            bar_idx = (beat_idx // 4) % len(bass_notes_hz)
            freq = bass_notes_hz[bar_idx] * (1.0 if (beat_idx % 4) == 0 else 1.5)
            bass_len = min(int(beat_period * 1.6 * sample_rate), n_samples - start)
            if bass_len > 0:
                tb = np.arange(bass_len, dtype=np.float32) / float(sample_rate)
                wave_b = 0.22 * (np.sin(2.0 * np.pi * freq * tb) + 0.35 * np.sin(4.0 * np.pi * freq * tb))
                signal[start : start + bass_len] += wave_b * np.exp(-tb * 3.8)

        # Crisp dusty woodblock / rimshot on beats 2 and 4
        if (beat_idx % 4) in (1, 3):
            rim_len = min(int(0.11 * sample_rate), n_samples - start)
            if rim_len > 0:
                tr = np.arange(rim_len, dtype=np.float32) / float(sample_rate)
                rng = np.random.default_rng(1000 + beat_idx)
                noise = rng.standard_normal(rim_len).astype(np.float32)
                tone = np.sin(2.0 * np.pi * 880.0 * tr) + 0.6 * np.sin(2.0 * np.pi * 1340.0 * tr)
                signal[start : start + rim_len] += (0.20 * tone + 0.14 * noise) * np.exp(-tr * 38.0)

        beat_idx += 1

    # Soft normalize & convert to 16-bit stereo PCM
    peak = float(np.max(np.abs(signal))) if len(signal) else 0.0
    if peak > 1e-6:
        signal = signal / peak * 0.85
    pcm = np.clip(signal * 32767.0, -32768.0, 32767.0).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).ravel()

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(stereo.tobytes())
    return out_wav
