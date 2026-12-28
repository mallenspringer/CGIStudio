"""Thread-safe EventHub and async multi-worker JobManager with per-target FIFO and single GPU lock."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..config import StudioConfig, default_repo_root
from ..contracts import AssetSpec, AudioAnalysis, JobKind, JobRecord, ProjectSpec, ShotSpec
from ..db import GPU_JOB_KINDS, JobQueueStore
from ..workers.agy_worker import AgyWorker
from ..workers.blender_backend import (
    BlenderBackend,
    assemble_project_mp4,
    extract_shot_thumbnails,
    probe_video,
)
from ..workers.godot_backend import GodotBackend
from .audio_service import analyze_audio_wav
from .plugin_discovery import PluginDiscoveryService
from .plugin_validator import smoke_test_blender_plugin
from .project_store import ProjectStore
from .voice_service import transcribe_audio_file


_ETA_RE = re.compile(r"\[ETA\s+(\d+(?:\.\d+)?)s\]")


def compute_shot_input_hash(
    pdir: Path,
    proj: ProjectSpec,
    shot_spec: ShotSpec,
    tier_name: str,
    tier_dump: dict[str, Any],
    max_frames: int | None = None,
    backend_name: str = "blender",
) -> str:
    """Compute a deterministic SHA-256 hash over shot spec, script, backend, referenced assets, and tier config."""
    h = hashlib.sha256()
    h.update(f"backend={backend_name}|tier={tier_name}|max_frames={max_frames}".encode("utf-8"))
    h.update(json.dumps(tier_dump, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    h.update(shot_spec.model_dump_json().encode("utf-8"))

    shot_script = pdir / "shots" / shot_spec.shot_id / f"render_{shot_spec.shot_id}.py"
    if shot_script.exists():
        h.update(shot_script.read_bytes())

    common_script = pdir / "shots" / "_saloon_shot_common.py"
    if common_script.exists():
        h.update(common_script.read_bytes())

    asset_map = {a.id: a for a in proj.assets}
    for ref_id in sorted(set(shot_spec.asset_refs)):
        asset = asset_map.get(ref_id)
        if asset is None:
            continue
        h.update(f"asset:{ref_id}:{asset.content_hash or ''}".encode("utf-8"))
        if asset.blend_path:
            bp = pdir / asset.blend_path
            if bp.exists():
                st = bp.stat()
                h.update(f"{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
    return f"sha256:{h.hexdigest()}"


ProgressCallback = Callable[[float, str], None]
JobHandler = Callable[[JobRecord, Path, ProgressCallback, threading.Event], dict[str, Any]]


class EventHub:
    """Broadcasts job & shot updates from worker threads to asyncio WebSocket subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = {}

    def subscribe(self, project_id: str) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(project_id, set()).add((loop, queue))
        return loop, queue

    def unsubscribe(
        self,
        project_id: str,
        subscriber: tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]],
    ) -> None:
        with self._lock:
            subs = self._subscribers.get(project_id)
            if subs is not None:
                subs.discard(subscriber)
                if not subs:
                    self._subscribers.pop(project_id, None)

    def publish(self, project_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._subscribers.get(project_id, ()))
        for loop, queue in targets:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:
                # Loop already closed; ignore stale subscriber.
                pass


class ProjectJobRunner:
    """Executes SQLite-queued jobs for a single project respecting FIFO-per-target and 1 GPU slot."""

    def __init__(
        self,
        project_id: str,
        project_dir: Path,
        config: StudioConfig,
        event_hub: EventHub,
        handlers: dict[str, JobHandler] | None = None,
        mock_agy: bool = False,
        max_workers: int = 4,
    ) -> None:
        self.project_id = project_id
        self.project_dir = Path(project_dir)
        self.config = config
        self.event_hub = event_hub
        self.store = JobQueueStore(self.project_dir / "studio.db")
        self._logs_dir = self.project_dir / "logs"
        self._logs_dir.mkdir(parents=True, exist_ok=True)
        self._kit_root = Path(config.paths.cgi_studio_kit_root)
        self._mock_agy = mock_agy

        self._handlers: dict[str, JobHandler] = self._build_default_handlers()
        if handlers:
            self._handlers.update(handlers)

        self._cond = threading.Condition()
        self._active_targets: set[str] = set()
        self._gpu_busy: bool = False
        self._cancel_events: dict[str, threading.Event] = {}
        self._stopping: bool = False

        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix=f"cgi-{project_id}")
        self._dispatcher = threading.Thread(
            target=self._dispatch_loop,
            name=f"cgi-dispatch-{project_id}",
            daemon=True,
        )
        self._dispatcher.start()

    def _snapshot_plugin_manifests(self) -> dict[str, float]:
        addons_dir = self._kit_root / "blender_addons"
        if not addons_dir.exists():
            return {}
        return {
            m.parent.name: m.stat().st_mtime
            for m in addons_dir.glob("*/manifest.json")
        }

    def _post_author_plugin_verify(
        self,
        before: dict[str, float],
        target_plugin_id: str | None,
        progress_cb: ProgressCallback,
    ) -> list[dict[str, Any]]:
        after = self._snapshot_plugin_manifests()
        changed_ids = sorted(
            pid for pid, mtime in after.items() if pid not in before or before[pid] != mtime
        )
        if target_plugin_id and target_plugin_id in after and target_plugin_id not in changed_ids:
            changed_ids.append(target_plugin_id)

        smoke_results: list[dict[str, Any]] = []
        for pid in changed_ids:
            progress_cb(0.85, f"Smoke-testing Blender plugin '{pid}'...")
            res = smoke_test_blender_plugin(pid, self._kit_root, self.config.paths.blender_exe)
            smoke_results.append(res.model_dump())
            if not res.passed:
                raise RuntimeError(f"Plugin smoke test failed for '{pid}': {res.error or res.output}")

        discovery = PluginDiscoveryService(self._kit_root).discover()
        self.event_hub.publish(
            self.project_id,
            {
                "type": "plugins_refreshed",
                "project_id": self.project_id,
                "plugins": [p.model_dump() for p in discovery.plugins],
                "errors": discovery.errors,
                "smoke_results": smoke_results,
            },
        )
        return smoke_results

    def _build_default_handlers(self) -> dict[str, JobHandler]:
        def _append_chat_message(
            pdir: Path,
            role: str,
            text: str,
            job_id: str | None = None,
            conversation_id: str | None = None,
        ) -> dict[str, Any]:
            chat_file = pdir / "chat_history.json"
            data: dict[str, Any] = {"conversation_id": None, "messages": []}
            if chat_file.exists():
                try:
                    data = json.loads(chat_file.read_text(encoding="utf-8"))
                except Exception:
                    pass
            msg = {
                "id": f"msg_{uuid.uuid4().hex[:10]}",
                "role": role,
                "text": text,
                "job_id": job_id,
                "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
            messages = list(data.get("messages", []))
            messages.append(msg)
            data["messages"] = messages
            if conversation_id:
                data["conversation_id"] = conversation_id
            tmp = chat_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(chat_file)
            self.event_hub.publish(
                self.project_id,
                {
                    "type": "chat_message",
                    "project_id": self.project_id,
                    "message": msg,
                    "conversation_id": data.get("conversation_id"),
                },
            )
            return msg

        def run_agy(
            job: JobRecord,
            pdir: Path,
            progress_cb: ProgressCallback,
            cancel_event: threading.Event,
        ) -> dict[str, Any]:
            payload = json.loads(job.payload_json or "{}")
            prompt = str(payload.get("prompt", ""))
            conv_id = payload.get("conversation_id")
            shot_id = payload.get("shot_id")
            asset_id = payload.get("asset_id")
            use_mock = (
                self._mock_agy
                or bool(payload.get("mock", False))
                or os.environ.get("CGISTUDIO_MOCK_AGY") == "1"
            )

            if job.kind == "agent_annotate" and isinstance(shot_id, str) and shot_id:
                _update_shot_summary(pdir, shot_id, {"status": "agent_editing"})

            is_author_job = job.kind == "agent_author_plugin" or bool(payload.get("author_plugin_request", False))
            manifests_before = self._snapshot_plugin_manifests() if is_author_job else {}

            extra_dirs = (
                [Path(self.config.paths.game_studio_kit_root)]
                if self.config.paths.game_studio_kit_root
                else []
            )
            worker = AgyWorker(
                self.config.paths.agy_cli_exe,
                self._kit_root,
                mock_mode=use_mock,
                extra_dirs=extra_dirs,
            )
            try:
                res = worker.run_prompt(
                    prompt=prompt,
                    project_root=pdir,
                    log_cb=lambda line: progress_cb(job.progress, line),
                    cancel_event=cancel_event,
                    conversation_id=conv_id if isinstance(conv_id, str) else None,
                    unattended=bool(payload.get("unattended", True)),
                )
            except Exception:
                if job.kind == "agent_annotate" and isinstance(shot_id, str) and shot_id:
                    _update_shot_summary(pdir, shot_id, {"status": "dirty"})
                raise

            if cancel_event.is_set():
                if job.kind == "agent_annotate" and isinstance(shot_id, str) and shot_id:
                    _update_shot_summary(pdir, shot_id, {"status": "dirty"})
                raise InterruptedError("Job canceled.")
            if not res.succeeded:
                if job.kind == "agent_annotate" and isinstance(shot_id, str) and shot_id:
                    _update_shot_summary(pdir, shot_id, {"status": "dirty"})
                raise RuntimeError(res.error or f"agy exited with {res.exit_code}")

            chained_job_id: str | None = None
            if job.kind == "agent_annotate" and isinstance(shot_id, str) and shot_id:
                if payload.get("auto_render", True):
                    tier = str(payload.get("requested_render_tier", "blocking"))
                    chained = self.enqueue(
                        kind="render_shot",
                        target_key=f"shot:{shot_id}",
                        payload={
                            "shot_id": shot_id,
                            "tier": tier,
                            "max_frames": payload.get("max_frames"),
                        },
                        priority=45,
                    )
                    chained_job_id = chained.id
                else:
                    _update_shot_summary(pdir, shot_id, {"status": "dirty"})
            elif job.kind == "agent_annotate" and isinstance(asset_id, str) and asset_id:
                if payload.get("auto_rebuild", False):
                    proj_file = pdir / "project.json"
                    if proj_file.exists():
                        proj = ProjectSpec.model_validate_json(proj_file.read_text(encoding="utf-8"))
                        asset = next((a for a in proj.assets if a.id == asset_id), None)
                        if asset is not None:
                            chained = self.enqueue(
                                kind="build_asset",
                                target_key=f"asset:{asset_id}",
                                payload={"asset": asset.model_dump()},
                                priority=45,
                            )
                            chained_job_id = chained.id
            elif job.kind in ("agent_chat", "agent_author_plugin"):
                reply_text = res.output_text or "(Completed with no text output.)"
                if is_author_job:
                    smoke_results = self._post_author_plugin_verify(
                        manifests_before,
                        payload.get("target_plugin_id"),
                        progress_cb,
                    )
                    if smoke_results:
                        names = ", ".join(r["plugin_id"] for r in smoke_results)
                        reply_text += f"\n\n[Plugin Smoke Test Passed: {names}]"
                _append_chat_message(
                    pdir,
                    role="assistant",
                    text=reply_text,
                    job_id=job.id,
                    conversation_id=res.conversation_id,
                )

            if job.kind == "agent_annotate" and is_author_job:
                self._post_author_plugin_verify(
                    manifests_before,
                    payload.get("target_plugin_id"),
                    progress_cb,
                )

            return {
                "output_text": res.output_text,
                "conversation_id": res.conversation_id,
                "event_count": len(res.events),
                "chained_job_id": chained_job_id,
            }

        def _update_shot_summary(pdir: Path, shot_id: str, updates: dict[str, Any]) -> None:
            project_json = pdir / "project.json"
            if not project_json.exists():
                return
            proj = ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))
            updated_shot = None
            new_shots = []
            for s in proj.shots:
                if s.id == shot_id:
                    updated_shot = s.model_copy(update=updates)
                    new_shots.append(updated_shot)
                else:
                    new_shots.append(s)
            if updated_shot is None:
                return
            proj.shots = new_shots
            tmp = project_json.with_suffix(".json.tmp")
            tmp.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
            tmp.replace(project_json)
            self.event_hub.publish(
                self.project_id,
                {"type": "shot_updated", "project_id": self.project_id, "shot": updated_shot.model_dump()},
            )

        def run_render_shot(
            job: JobRecord,
            pdir: Path,
            progress_cb: ProgressCallback,
            cancel_event: threading.Event,
        ) -> dict[str, Any]:
            payload = json.loads(job.payload_json or "{}")
            shot_id = str(payload["shot_id"])
            tier_name = str(payload.get("tier", "blocking"))
            max_frames = int(payload["max_frames"]) if payload.get("max_frames") is not None else None
            force_rerender = bool(payload.get("force_rerender", False))
            resume = bool(payload.get("resume", True))
            tier = self.config.render_tiers[tier_name]
            spec_path = pdir / "shots" / shot_id / "shot.json"
            shot_spec = ShotSpec.model_validate_json(spec_path.read_text(encoding="utf-8"))

            project_json = pdir / "project.json"
            proj_before = (
                ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))
                if project_json.exists()
                else None
            )
            cur_shot_before = (
                next((s for s in proj_before.shots if s.id == shot_id), None)
                if proj_before is not None
                else None
            )
            backend_name = (
                cur_shot_before.backend
                if cur_shot_before is not None
                else (proj_before.default_backend if proj_before is not None else "blender")
            )
            input_hash = (
                compute_shot_input_hash(
                    pdir,
                    proj_before,
                    shot_spec,
                    tier_name,
                    tier.model_dump(),
                    max_frames=max_frames,
                    backend_name=backend_name,
                )
                if proj_before is not None
                else None
            )

            proxy_rel = f"shots/{shot_id}/proxy_{tier_name}.mp4"
            proxy_path = pdir / proxy_rel
            if (
                not force_rerender
                and cur_shot_before is not None
                and input_hash is not None
                and cur_shot_before.render_input_hashes.get(tier_name) == input_hash
                and proxy_path.exists()
                and proxy_path.stat().st_size > 0
            ):
                progress_cb(1.0, f"Skipped unchanged shot {shot_id} ({tier_name}) — content hash matches.")
                return {
                    "shot_id": shot_id,
                    "tier": tier_name,
                    "proxy_mp4_path": proxy_rel,
                    "thumbnails": cur_shot_before.thumbnails.get(tier_name, []),
                    "skipped": True,
                    "render_input_hash": input_hash,
                    "content_hash": cur_shot_before.content_hash,
                }

            # Bug #4 fix: never reuse stale PNG frames when input_hash changed or force_rerender is set.
            frames_dir = pdir / "shots" / shot_id / "frames" / tier_name
            frames_dir.mkdir(parents=True, exist_ok=True)
            hash_marker = frames_dir / "_render_input_hash.txt"
            marker_matches = (
                input_hash is not None
                and hash_marker.exists()
                and hash_marker.read_text(encoding="utf-8").strip() == input_hash
            )
            if force_rerender or not marker_matches:
                for old_png in frames_dir.glob("frame_*.png"):
                    old_png.unlink(missing_ok=True)
                if input_hash is not None:
                    hash_marker.write_text(input_hash, encoding="utf-8")
                effective_resume = False
            else:
                # Only pass --resume if the project's shot common script supports it
                common_py = pdir / "shots" / "_saloon_shot_common.py"
                supports_resume = (
                    not common_py.exists()
                    or "--resume" in common_py.read_text(encoding="utf-8", errors="ignore")
                )
                effective_resume = resume and supports_resume

            _update_shot_summary(pdir, shot_id, {"status": "rendering"})

            if backend_name == "godot":
                backend = GodotBackend(
                    self.config.paths.godot_console_exe,
                    self.config.paths.ffmpeg_exe,
                    self.config.paths.ffprobe_exe,
                    project_root=pdir,
                )
            else:
                backend = BlenderBackend(
                    self.config.paths.blender_exe,
                    self.config.paths.ffmpeg_exe,
                    self.config.paths.ffprobe_exe,
                    project_root=pdir,
                )
            res = backend.render_shot(
                shot_spec,
                tier,
                self._kit_root,
                progress_cb,
                cancel_event,
                tier_name=tier_name,
                max_frames=max_frames,
                resume=effective_resume,
            )
            if cancel_event.is_set():
                _update_shot_summary(pdir, shot_id, {"status": "dirty"})
                raise InterruptedError("Render canceled.")
            if not res.succeeded:
                _update_shot_summary(pdir, shot_id, {"status": "failed"})
                raise RuntimeError(res.error or "Render failed.")

            thumb_rel_paths: list[str] = []
            if res.frames_dir is not None:
                thumbs = extract_shot_thumbnails(
                    res.frames_dir,
                    pdir / "shots" / shot_id / "thumbs",
                    tier_name=tier_name,
                    count=3,
                )
                thumb_rel_paths = [f"shots/{shot_id}/thumbs/{t.name}" for t in thumbs]

            content_hash: str | None = None
            if res.proxy_mp4_path is not None and res.proxy_mp4_path.exists():
                content_hash = f"sha256:{hashlib.sha256(res.proxy_mp4_path.read_bytes()).hexdigest()}"

            if project_json.exists():
                proj = ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))
                cur_shot = next((s for s in proj.shots if s.id == shot_id), None)
                if cur_shot is not None:
                    merged_proxies = dict(cur_shot.proxy_paths)
                    merged_proxies[tier_name] = proxy_rel
                    merged_thumbs = dict(cur_shot.thumbnails)
                    merged_thumbs[tier_name] = thumb_rel_paths
                    merged_inputs = dict(cur_shot.render_input_hashes)
                    if input_hash is not None:
                        merged_inputs[tier_name] = input_hash
                    _update_shot_summary(
                        pdir,
                        shot_id,
                        {
                            "status": "ready",
                            "dirty": False,
                            "active_proxy_tier": tier_name,
                            "proxy_paths": merged_proxies,
                            "thumbnails": merged_thumbs,
                            "content_hash": content_hash,
                            "render_input_hashes": merged_inputs,
                        },
                    )

            return {
                "shot_id": shot_id,
                "tier": tier_name,
                "proxy_mp4_path": proxy_rel,
                "thumbnails": thumb_rel_paths,
                "frame_count": res.frame_count,
                "skipped": False,
                "render_input_hash": input_hash,
                "content_hash": content_hash,
            }

        def run_export_mp4(
            job: JobRecord,
            pdir: Path,
            progress_cb: ProgressCallback,
            _cancel_event: threading.Event,
        ) -> dict[str, Any]:
            payload = json.loads(job.payload_json or "{}")
            tier_name = str(payload.get("tier", "blocking"))
            tier = self.config.render_tiers[tier_name]
            project_json = pdir / "project.json"
            proj = ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))

            ordered_shots = sorted(proj.shots, key=lambda s: (s.order, s.id))
            clips: list[Path] = []
            shot_trims: list[tuple[int, int]] = []
            for s in ordered_shots:
                rel = s.proxy_paths.get(tier_name) or s.proxy_paths.get(s.active_proxy_tier)
                if not rel:
                    raise RuntimeError(f"Shot '{s.id}' has no rendered clip for tier '{tier_name}'.")
                clip_path = pdir / rel
                if not clip_path.exists():
                    raise RuntimeError(f"Rendered clip missing on disk for shot '{s.id}': {clip_path}")
                clips.append(clip_path)
                shot_trims.append((int(s.trim_in_frames or 0), int(s.trim_out_frames or 0)))

            shot_index_by_id = {s.id: i for i, s in enumerate(ordered_shots)}
            transition_tuples: list[tuple[int, str, float]] = []
            for tr in proj.transitions:
                i_from = shot_index_by_id.get(tr.from_shot_id)
                i_to = shot_index_by_id.get(tr.to_shot_id)
                if i_from is not None and i_to == i_from + 1:
                    transition_tuples.append(
                        (i_from, tr.kind, tr.duration_frames / float(max(1, proj.fps)))
                    )

            progress_cb(0.25, f"Assembling {len(clips)} shot(s) at {tier.width}x{tier.height}...")
            active_audio: list[tuple[Path, float, float, float, float]] = [
                (
                    pdir / t.wav_path,
                    t.offset_sec,
                    t.volume,
                    float(t.trim_in_sec or 0.0),
                    float(t.trim_out_sec or 0.0),
                )
                for t in proj.audio_tracks
                if not t.muted and (pdir / t.wav_path).exists()
            ]
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            out_name = f"{proj.project_id}_{tier_name}_{ts}.mp4"
            out_mp4 = pdir / "exports" / out_name
            assemble_project_mp4(
                clips,
                out_mp4,
                width=tier.width,
                height=tier.height,
                fps=proj.fps,
                ffmpeg_exe=self.config.paths.ffmpeg_exe,
                ffprobe_exe=self.config.paths.ffprobe_exe,
                audio_tracks=active_audio or None,
                shot_trims=shot_trims,
                transitions=transition_tuples or None,
            )
            probe = probe_video(out_mp4, self.config.paths.ffprobe_exe)
            rel_export = f"exports/{out_name}"
            self.event_hub.publish(
                self.project_id,
                {
                    "type": "export_ready",
                    "project_id": self.project_id,
                    "export_path": rel_export,
                    "probe": probe,
                },
            )
            progress_cb(1.0, f"Exported MP4: {rel_export}")
            return {"export_path": rel_export, "probe": probe}

        def run_build_asset(
            job: JobRecord,
            pdir: Path,
            progress_cb: ProgressCallback,
            cancel_event: threading.Event,
        ) -> dict[str, Any]:
            _ = cancel_event
            payload = json.loads(job.payload_json or "{}")
            asset = AssetSpec.model_validate(payload["asset"])
            if backend_name == "godot":
                backend = GodotBackend(
                    self.config.paths.godot_console_exe,
                    self.config.paths.ffmpeg_exe,
                    self.config.paths.ffprobe_exe,
                    project_root=pdir,
                )
            else:
                backend = BlenderBackend(
                    self.config.paths.blender_exe,
                    self.config.paths.ffmpeg_exe,
                    self.config.paths.ffprobe_exe,
                    project_root=pdir,
                )
            res = backend.build_asset(asset, self._kit_root, lambda line: progress_cb(0.5, line))
            if not res.succeeded:
                raise RuntimeError(res.error or "Asset build failed.")

            glb_hash: str | None = None
            if res.glb_path is not None and res.glb_path.exists():
                digest = hashlib.sha256(res.glb_path.read_bytes()).hexdigest()
                glb_hash = f"sha256:{digest}"

            project_json = pdir / "project.json"
            dirty_shots: list[Any] = []
            if project_json.exists():
                proj = ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))
                updated_assets = []
                for existing in proj.assets:
                    if existing.id == asset.id:
                        updated_assets.append(
                            existing.model_copy(
                                update={
                                    "blend_path": asset.blend_path or f"assets/{asset.id}/{asset.id}.blend",
                                    "glb_path": asset.glb_path or f"assets/{asset.id}/{asset.id}.glb",
                                    "content_hash": glb_hash,
                                }
                            )
                        )
                    else:
                        updated_assets.append(existing)
                proj.assets = updated_assets

                # Automatically mark shots referencing this rebuilt asset as dirty
                new_shots = []
                for s in proj.shots:
                    spec_file = pdir / "shots" / s.id / "shot.json"
                    refs: list[str] = []
                    if spec_file.exists():
                        try:
                            refs = ShotSpec.model_validate_json(spec_file.read_text(encoding="utf-8")).asset_refs
                        except Exception:
                            refs = []
                    if asset.id in refs:
                        updated_s = s.model_copy(update={"dirty": True, "status": "dirty"})
                        new_shots.append(updated_s)
                        dirty_shots.append(updated_s)
                    else:
                        new_shots.append(s)
                proj.shots = new_shots

                tmp = project_json.with_suffix(".json.tmp")
                tmp.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
                tmp.replace(project_json)

            self.event_hub.publish(
                self.project_id,
                {
                    "type": "asset_updated",
                    "project_id": self.project_id,
                    "asset_id": asset.id,
                    "glb_path": asset.glb_path or f"assets/{asset.id}/{asset.id}.glb",
                    "content_hash": glb_hash,
                },
            )
            for ds in dirty_shots:
                self.event_hub.publish(
                    self.project_id,
                    {"type": "shot_updated", "project_id": self.project_id, "shot": ds.model_dump()},
                )
            return {
                "asset_id": asset.id,
                "blend_path": str(res.blend_path) if res.blend_path else None,
                "glb_path": str(res.glb_path) if res.glb_path else None,
                "content_hash": glb_hash,
            }

        def run_analyze_audio(
            job: JobRecord,
            pdir: Path,
            progress_cb: ProgressCallback,
            _cancel_event: threading.Event,
        ) -> dict[str, Any]:
            payload = json.loads(job.payload_json or "{}")
            track_id = str(payload["track_id"])
            project_json = pdir / "project.json"
            if not project_json.exists():
                raise FileNotFoundError(f"project.json not found in {pdir}")
            proj = ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))
            track = next((t for t in proj.audio_tracks if t.id == track_id), None)
            if track is None:
                raise FileNotFoundError(f"Audio track '{track_id}' not found in project.")
            wav_path = pdir / track.wav_path
            if not wav_path.exists():
                raise FileNotFoundError(f"Audio WAV file not found: {wav_path}")

            analysis_rel = f"audio/{track_id}.analysis.json"
            analysis: AudioAnalysis = analyze_audio_wav(
                wav_path=wav_path,
                track_id=track_id,
                out_json_path=pdir / analysis_rel,
                fps=proj.fps,
                ffmpeg_exe=self.config.paths.ffmpeg_exe,
                progress_cb=progress_cb,
            )
            updated_track = track.model_copy(
                update={
                    "analysis_path": analysis_rel,
                    "duration_sec": analysis.duration_sec,
                    "bpm": analysis.bpm,
                }
            )
            proj.audio_tracks = [
                updated_track if t.id == track_id else t for t in proj.audio_tracks
            ]
            tmp = project_json.with_suffix(".json.tmp")
            tmp.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
            tmp.replace(project_json)

            self.event_hub.publish(
                self.project_id,
                {
                    "type": "audio_updated",
                    "project_id": self.project_id,
                    "track": updated_track.model_dump(),
                    "analysis": analysis.model_dump(),
                },
            )
            return {
                "track_id": track_id,
                "analysis_path": analysis_rel,
                "bpm": analysis.bpm,
                "beat_count": len(analysis.beats_sec),
                "onset_count": len(analysis.onsets_sec),
            }

        def run_transcribe_voice(
            job: JobRecord,
            pdir: Path,
            progress_cb: ProgressCallback,
            _cancel_event: threading.Event,
        ) -> dict[str, Any]:
            payload = json.loads(job.payload_json or "{}")
            audio_rel = str(payload["audio_rel_path"])
            audio_path = pdir / audio_rel
            progress_cb(0.25, f"Transcribing voice note {audio_rel}...")
            res = transcribe_audio_file(
                audio_path=audio_path,
                whisper_cli_exe=self.config.paths.whisper_cli_exe,
                whisper_model_path=self.config.paths.whisper_model_path,
                repo_root=default_repo_root(),
                ffmpeg_exe=self.config.paths.ffmpeg_exe,
                mock_mode=(self._mock_agy or bool(payload.get("mock", False))),
            )
            progress_cb(1.0, res.transcript if res.succeeded else (res.error or "Transcription unavailable."))
            return {
                "succeeded": res.succeeded,
                "available": res.available,
                "transcript": res.transcript,
                "engine": res.engine,
                "error": res.error,
            }

        return {
            "agent_annotate": run_agy,
            "agent_chat": run_agy,
            "agent_author_plugin": run_agy,
            "render_shot": run_render_shot,
            "build_asset": run_build_asset,
            "export_mp4": run_export_mp4,
            "analyze_audio": run_analyze_audio,
            "transcribe_voice": run_transcribe_voice,
        }

    def enqueue(
        self,
        kind: JobKind,
        target_key: str,
        payload: dict[str, Any] | None = None,
        priority: int = 100,
        job_id: str | None = None,
    ) -> JobRecord:
        placeholder = job_id or None
        record = self.store.enqueue(
            kind=kind,
            target_key=target_key,
            payload=payload,
            priority=priority,
            log_path=str(self._logs_dir / f"{placeholder}.log") if placeholder else None,
            job_id=placeholder,
        )
        if record.log_path is None:
            log_file = self._logs_dir / f"{record.id}.log"
            with self.store._connect() as conn:  # noqa: SLF001
                conn.execute("UPDATE jobs SET log_path = ? WHERE id = ?", (str(log_file), record.id))
            record = record.model_copy(update={"log_path": str(log_file)})

        self.event_hub.publish(
            self.project_id,
            {"type": "job_enqueued", "project_id": self.project_id, "job": record.model_dump()},
        )
        with self._cond:
            self._cond.notify_all()
        return record

    def cancel(self, job_id: str) -> JobRecord | None:
        with self._cond:
            evt = self._cancel_events.get(job_id)
            if evt is not None:
                evt.set()
            was_running = evt is not None

        updated = self.store.cancel(job_id)
        record = self.store.get(job_id)
        if updated and record is not None and not was_running:
            self.event_hub.publish(
                self.project_id,
                {"type": "job_finished", "project_id": self.project_id, "job": record.model_dump()},
            )
        with self._cond:
            self._cond.notify_all()
        return record

    def read_log(self, job_id: str) -> str:
        record = self.store.get(job_id)
        if record is None or not record.log_path:
            return ""
        path = Path(record.log_path)
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""

    def _dispatch_loop(self) -> None:
        while True:
            with self._cond:
                if self._stopping:
                    return

                claimed = self.store.acquire_next_runnable(
                    active_target_keys=self._active_targets,
                    gpu_busy=self._gpu_busy,
                )
                if claimed is None:
                    self._cond.wait(timeout=0.5)
                    continue

                self._active_targets.add(claimed.target_key)
                if claimed.kind in GPU_JOB_KINDS:
                    self._gpu_busy = True
                cancel_evt = threading.Event()
                self._cancel_events[claimed.id] = cancel_evt

            self.event_hub.publish(
                self.project_id,
                {"type": "job_started", "project_id": self.project_id, "job": claimed.model_dump()},
            )
            self._executor.submit(self._run_job, claimed, cancel_evt)

    def _run_job(self, job: JobRecord, cancel_event: threading.Event) -> None:
        log_path = Path(job.log_path) if job.log_path else (self._logs_dir / f"{job.id}.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_lock = threading.Lock()

        def progress_cb(progress: float, line: str) -> None:
            clamped = max(0.0, min(1.0, float(progress)))
            if line:
                with log_lock:
                    with log_path.open("a", encoding="utf-8") as fh:
                        fh.write(line + "\n")
            eta_match = _ETA_RE.search(line)
            eta_sec = float(eta_match.group(1)) if eta_match else None
            self.store.update_progress(job.id, clamped)
            self.event_hub.publish(
                self.project_id,
                {
                    "type": "job_progress",
                    "project_id": self.project_id,
                    "job_id": job.id,
                    "target_key": job.target_key,
                    "progress": clamped,
                    "line": line,
                    "eta_sec": eta_sec,
                },
            )

        final_status = "succeeded"
        result: dict[str, Any] | None = None
        try:
            handler = self._handlers.get(job.kind)
            if handler is None:
                raise NotImplementedError(f"No handler registered for job kind '{job.kind}'.")
            if cancel_event.is_set():
                raise InterruptedError("Canceled before execution.")
            result = handler(job, self.project_dir, progress_cb, cancel_event)
            if cancel_event.is_set():
                final_status = "canceled"
        except InterruptedError as exc:
            final_status = "canceled"
            result = {"error": str(exc)}
        except Exception as exc:
            final_status = "canceled" if cancel_event.is_set() else "failed"
            result = {"error": str(exc)}
            with log_lock:
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(f"[ERROR] {exc}\n")
        finally:
            finished = self.store.mark_finished(job.id, final_status, result=result)  # type: ignore[arg-type]
            if finished is not None:
                self.event_hub.publish(
                    self.project_id,
                    {"type": "job_finished", "project_id": self.project_id, "job": finished.model_dump()},
                )
            with self._cond:
                self._active_targets.discard(job.target_key)
                if job.kind in GPU_JOB_KINDS:
                    self._gpu_busy = False
                self._cancel_events.pop(job.id, None)
                self._cond.notify_all()

    def shutdown(self, wait: bool = True) -> None:
        with self._cond:
            self._stopping = True
            for evt in self._cancel_events.values():
                evt.set()
            self._cond.notify_all()
        self._dispatcher.join(timeout=5.0)
        self._executor.shutdown(wait=wait)


class JobManager:
    """Lazily manages one ProjectJobRunner per project_id."""

    def __init__(
        self,
        config: StudioConfig,
        project_store: ProjectStore,
        event_hub: EventHub,
        custom_handlers: dict[str, JobHandler] | None = None,
        mock_agy: bool = False,
        kit_root: Path | None = None,
    ) -> None:
        self.config = config
        self.project_store = project_store
        self.event_hub = event_hub
        self._custom_handlers = custom_handlers
        self._mock_agy = mock_agy
        self._kit_root = Path(kit_root) if kit_root is not None else Path(config.paths.cgi_studio_kit_root)
        self._lock = threading.Lock()
        self._runners: dict[str, ProjectJobRunner] = {}

    def active_project_ids(self) -> list[str]:
        with self._lock:
            return list(self._runners.keys())

    def get_runner(self, project_id: str) -> ProjectJobRunner:
        pdir = self.project_store.project_dir(project_id)
        if not (pdir / "project.json").exists():
            raise FileNotFoundError(f"Project '{project_id}' not found.")
        with self._lock:
            runner = self._runners.get(project_id)
            if runner is None:
                effective_cfg = self.config.model_copy(
                    update={"paths": self.config.paths.model_copy(update={"cgi_studio_kit_root": str(self._kit_root)})}
                )
                runner = ProjectJobRunner(
                    project_id=project_id,
                    project_dir=pdir,
                    config=effective_cfg,
                    event_hub=self.event_hub,
                    handlers=self._custom_handlers,
                    mock_agy=self._mock_agy,
                )
                self._runners[project_id] = runner
            return runner

    def shutdown_all(self) -> None:
        with self._lock:
            runners = list(self._runners.values())
            self._runners.clear()
        for runner in runners:
            runner.shutdown(wait=True)
