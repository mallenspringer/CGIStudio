"""Local filesystem project store for ~/CGIProjects/<project_id>/."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..contracts import (
    ProjectSpec,
    RenderBackendName,
    SceneSpec,
    ShotSpec,
    ShotSummary,
)
from ..db import JobQueueStore


_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, path)


def validate_identifier(value: str, label: str = "id") -> str:
    if not _SAFE_ID_RE.match(value):
        raise ValueError(
            f"Invalid {label} '{value}'. Must match ^[a-z0-9][a-z0-9_-]{{0,63}}$."
        )
    return value


class ProjectStore:
    """Manages local CGIStudio project directories, atomic JSON specs, and per-project DB init."""

    def __init__(self, projects_root: Path) -> None:
        self.projects_root = Path(projects_root).expanduser().resolve()
        self.projects_root.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        validate_identifier(project_id, "project_id")
        resolved = (self.projects_root / project_id).resolve()
        if resolved.parent != self.projects_root:
            raise ValueError(f"Path traversal rejected for project_id '{project_id}'.")
        return resolved

    def resolve_project_file(self, project_id: str, relative_path: str) -> Path:
        base = self.project_dir(project_id)
        candidate = (base / relative_path).resolve()
        try:
            candidate.relative_to(base)
        except ValueError as exc:
            raise ValueError(f"Path '{relative_path}' escapes project directory.") from exc
        return candidate

    def list_projects(self) -> list[ProjectSpec]:
        results: list[ProjectSpec] = []
        if not self.projects_root.exists():
            return results
        for child in sorted(self.projects_root.iterdir()):
            if not child.is_dir():
                continue
            project_json = child / "project.json"
            if not project_json.exists():
                continue
            try:
                results.append(ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8")))
            except Exception:
                continue
        results.sort(key=lambda p: p.project_id)
        return results

    def create_project(
        self,
        project_id: str,
        title: str,
        fps: int = 24,
        default_backend: RenderBackendName = "blender",
        concept_prompt: str = "",
        preset_id: str | None = None,
        audio_channels_expanded: bool = False,
    ) -> ProjectSpec:
        pdir = self.project_dir(project_id)
        if (pdir / "project.json").exists():
            raise FileExistsError(f"Project '{project_id}' already exists.")

        for sub in ("assets", "shots", "audio", "annotations", "exports", "logs"):
            (pdir / sub).mkdir(parents=True, exist_ok=True)

        spec = ProjectSpec(
            project_id=project_id,
            title=title.strip() or project_id,
            fps=fps,
            default_backend=default_backend,
            concept_prompt=concept_prompt,
            preset_id=preset_id,
            audio_channels_expanded=audio_channels_expanded,
        )
        self.save_project(spec)
        JobQueueStore(pdir / "studio.db")
        return spec

    def get_project(self, project_id: str) -> ProjectSpec:
        pdir = self.project_dir(project_id)
        project_json = pdir / "project.json"
        if not project_json.exists():
            raise FileNotFoundError(f"Project '{project_id}' not found.")
        return ProjectSpec.model_validate_json(project_json.read_text(encoding="utf-8"))

    def save_project(self, spec: ProjectSpec) -> ProjectSpec:
        pdir = self.project_dir(spec.project_id)
        _atomic_write_text(pdir / "project.json", spec.model_dump_json(indent=2))
        return spec

    def upsert_scene(self, project_id: str, scene: SceneSpec) -> ProjectSpec:
        validate_identifier(scene.id, "scene_id")
        project = self.get_project(project_id)
        remaining = [s for s in project.scenes if s.id != scene.id]
        remaining.append(scene)
        remaining.sort(key=lambda s: (s.order, s.id))
        project.scenes = remaining
        return self.save_project(project)

    def upsert_shot(
        self,
        project_id: str,
        shot: ShotSummary,
        shot_spec: ShotSpec | None = None,
    ) -> ProjectSpec:
        validate_identifier(shot.id, "shot_id")
        validate_identifier(shot.scene_id, "scene_id")
        project = self.get_project(project_id)

        remaining = [s for s in project.shots if s.id != shot.id]
        remaining.append(shot)
        remaining.sort(key=lambda s: (s.order, s.id))
        project.shots = remaining

        # Ensure shot is referenced by its scene (remove from other scenes if moved)
        for scene in project.scenes:
            if scene.id == shot.scene_id:
                if shot.id not in scene.shot_ids:
                    scene.shot_ids.append(shot.id)
            elif shot.id in scene.shot_ids:
                scene.shot_ids = [sid for sid in scene.shot_ids if sid != shot.id]

        shot_dir = self.project_dir(project_id) / "shots" / shot.id
        shot_dir.mkdir(parents=True, exist_ok=True)
        spec_file = shot_dir / "shot.json"
        if shot_spec is not None:
            _atomic_write_text(spec_file, shot_spec.model_dump_json(indent=2))
        elif not spec_file.exists():
            default_spec = ShotSpec(
                shot_id=shot.id,
                scene_id=shot.scene_id,
                description=shot.name,
                duration_frames=shot.duration_frames,
                fps=project.fps,
            )
            _atomic_write_text(spec_file, default_spec.model_dump_json(indent=2))

        return self.save_project(project)

    def get_shot_spec(self, project_id: str, shot_id: str) -> ShotSpec:
        validate_identifier(shot_id, "shot_id")
        spec_file = self.project_dir(project_id) / "shots" / shot_id / "shot.json"
        if not spec_file.exists():
            raise FileNotFoundError(f"Shot spec not found: '{project_id}/{shot_id}'.")
        return ShotSpec.model_validate_json(spec_file.read_text(encoding="utf-8"))

    def save_shot_spec(self, project_id: str, shot_spec: ShotSpec) -> ShotSpec:
        validate_identifier(shot_spec.shot_id, "shot_id")
        spec_file = self.project_dir(project_id) / "shots" / shot_spec.shot_id / "shot.json"
        _atomic_write_text(spec_file, shot_spec.model_dump_json(indent=2))
        return shot_spec
