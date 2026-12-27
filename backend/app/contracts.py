"""Phase 0 blocking data contracts matching dev_docs/01_DATA_CONTRACTS.md."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


AssetKind = Literal["set", "character", "prop", "material"]
AssetSourceKind = Literal["procedural", "imported"]
AudioChannel = Literal["main", "foley", "dialog", "music", "narration"]
TransitionKind = Literal["crossfade", "fade_black", "dip_white", "wipe_left", "wipe_right"]
ShotStatus = Literal["pending", "ready", "dirty", "agent_editing", "rendering", "failed"]
RenderBackendName = Literal["blender", "godot"]
StrokeTool = Literal["pen", "arrow", "box", "circle"]
JobKind = Literal[
    "agent_annotate",
    "agent_chat",
    "agent_author_plugin",
    "build_asset",
    "render_shot",
    "export_mp4",
    "analyze_audio",
    "transcribe_voice",
]
JobStatus = Literal["queued", "running", "succeeded", "failed", "canceled"]
PluginEngine = Literal["blender", "godot"]
PluginCategory = Literal[
    "camera",
    "lighting",
    "grading",
    "physics",
    "rigging",
    "animation",
    "modeling",
    "materials",
    "audio_sync",
    "vfx",
]
PluginParamType = Literal["float", "int", "bool", "string", "enum", "color"]


class AssetSpec(BaseModel):
    id: str
    name: str
    kind: AssetKind
    script_path: str
    blend_path: str | None = None
    glb_path: str | None = None
    rigged: bool = False
    source_kind: AssetSourceKind = "procedural"
    content_hash: str | None = None


class SceneSpec(BaseModel):
    id: str
    name: str
    order: int = Field(ge=0)
    color: str = "#d97706"
    shot_ids: list[str] = Field(default_factory=list)


class ShotSummary(BaseModel):
    id: str
    scene_id: str
    name: str
    order: int = Field(ge=0)
    duration_frames: int = Field(gt=0)
    backend: RenderBackendName = "blender"
    script_path: str
    spec_path: str
    status: ShotStatus = "pending"
    dirty: bool = True
    active_proxy_tier: str = "blocking"
    proxy_paths: dict[str, str] = Field(default_factory=dict)
    thumbnails: dict[str, list[str]] = Field(default_factory=dict)
    content_hash: str | None = None
    render_input_hashes: dict[str, str] = Field(default_factory=dict)
    trim_in_frames: int = Field(default=0, ge=0)
    trim_out_frames: int = Field(default=0, ge=0)


class AudioTrackRef(BaseModel):
    id: str
    name: str
    wav_path: str
    analysis_path: str | None = None
    duration_sec: float | None = Field(default=None, ge=0.0)
    bpm: float | None = None
    offset_sec: float = 0.0
    volume: float = Field(default=1.0, ge=0.0, le=2.0)
    muted: bool = False
    channel: AudioChannel = "main"
    trim_in_sec: float = Field(default=0.0, ge=0.0)
    trim_out_sec: float = Field(default=0.0, ge=0.0)


class TransitionSpec(BaseModel):
    id: str
    from_shot_id: str
    to_shot_id: str
    kind: TransitionKind = "crossfade"
    duration_frames: int = Field(default=12, ge=1, le=240)
    scene_boundary: bool = False


class ProjectSpec(BaseModel):
    schema_version: int = 1
    project_id: str
    title: str
    fps: int = Field(default=24, gt=0)
    default_backend: RenderBackendName = "blender"
    active_preview_tier: str = "blocking"
    concept_prompt: str = ""
    preset_id: str | None = None
    audio_channels_expanded: bool = False
    assets: list[AssetSpec] = Field(default_factory=list)
    scenes: list[SceneSpec] = Field(default_factory=list)
    shots: list[ShotSummary] = Field(default_factory=list)
    audio_tracks: list[AudioTrackRef] = Field(default_factory=list)
    transitions: list[TransitionSpec] = Field(default_factory=list)


class CameraSpec(BaseModel):
    focal_length_mm: float = Field(default=50.0, gt=0.0)
    fstop: float = Field(default=2.8, gt=0.0)
    use_dof: bool = True
    movement: str = "static"
    dutch_roll_deg: float = 0.0
    focus_object_name: str | None = None
    focus_distance: float | None = Field(default=None, gt=0.0)


class LightingSpec(BaseModel):
    preset: str = "western_saloon"
    intensity_scale: float = Field(default=1.0, gt=0.0)
    rim_boost: float = Field(default=1.2, ge=0.0)


class GradingSpec(BaseModel):
    view_transform: str = "AgX"
    look: str = "AgX - Medium High Contrast"
    exposure: float = 0.0
    compositor_preset: str = "western_master"


class PluginInvocation(BaseModel):
    plugin_id: str
    operation_id: str
    params: dict[str, Any] = Field(default_factory=dict)


class ShotSpec(BaseModel):
    schema_version: int = 1
    shot_id: str
    scene_id: str
    description: str
    duration_frames: int = Field(gt=0)
    fps: int = Field(default=24, gt=0)
    asset_refs: list[str] = Field(default_factory=list)
    camera: CameraSpec = Field(default_factory=CameraSpec)
    lighting: LightingSpec = Field(default_factory=LightingSpec)
    grading: GradingSpec = Field(default_factory=GradingSpec)
    plugin_invocations: list[PluginInvocation] = Field(default_factory=list)


class DrawnStroke(BaseModel):
    tool: StrokeTool
    color: str = "#ef4444"
    width: float = Field(default=4.0, gt=0.0)
    points: list[tuple[float, float]] = Field(min_length=1)

    @field_validator("points")
    @classmethod
    def validate_normalized_points(cls, pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        for x, y in pts:
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError(f"Stroke point ({x}, {y}) must be normalized within [0.0, 1.0].")
        return pts


class SelectedPluginRef(BaseModel):
    plugin_id: str
    operation_id: str | None = None


class AnnotationPacket(BaseModel):
    schema_version: int = 1
    annotation_id: str
    project_id: str
    target_kind: Literal["shot", "asset"] = "shot"
    scene_id: str | None = None
    shot_id: str | None = None
    asset_id: str | None = None
    frame_in_shot: int = Field(default=0, ge=0)
    timecode_in_shot_sec: float = Field(default=0.0, ge=0.0)
    global_timecode_sec: float = Field(default=0.0, ge=0.0)
    instruction_text: str = ""
    voice_transcript: str | None = None
    drawn_strokes_json: list[DrawnStroke] = Field(default_factory=list)
    clean_frame_path: str | None = None
    annotated_frame_path: str | None = None
    selected_plugins: list[SelectedPluginRef] = Field(default_factory=list)
    author_plugin_request: bool = False
    audio_beat_context: dict[str, Any] | None = None
    requested_render_tier: str = "blocking"
    created_at_utc: str


class JobRecord(BaseModel):
    id: str
    kind: JobKind
    target_key: str
    status: JobStatus = "queued"
    priority: int = 100
    payload_json: str = "{}"
    result_json: str | None = None
    log_path: str | None = None
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


class PluginParamSpec(BaseModel):
    type: PluginParamType
    default: Any
    min: float | None = None
    max: float | None = None
    options: list[str] | None = None
    description: str | None = None


class PluginOperationSpec(BaseModel):
    id: str
    label: str
    callable: str
    description: str
    params: dict[str, PluginParamSpec] = Field(default_factory=dict)


class PluginManifest(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    engine: PluginEngine
    engine_min_version: str
    categories: list[PluginCategory] = Field(min_length=1)
    description: str
    entry_module: str
    manual_ui_panel: bool = True
    operations: list[PluginOperationSpec] = Field(min_length=1)


class AudioEnergyCurve(BaseModel):
    rms: list[float] = Field(default_factory=list)
    bass: list[float] = Field(default_factory=list)
    mid: list[float] = Field(default_factory=list)
    high: list[float] = Field(default_factory=list)


class AudioAnalysis(BaseModel):
    schema_version: int = 1
    track_id: str
    duration_sec: float = Field(ge=0.0)
    sample_rate: int = Field(gt=0)
    bpm: float = Field(gt=0.0)
    beats_sec: list[float] = Field(default_factory=list)
    downbeats_sec: list[float] = Field(default_factory=list)
    onsets_sec: list[float] = Field(default_factory=list)
    waveform_peaks: list[float] = Field(default_factory=list)
    energy_curve_24fps: AudioEnergyCurve = Field(default_factory=AudioEnergyCurve)
