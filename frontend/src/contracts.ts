/** Phase 0 TypeScript contracts mirroring dev_docs/01_DATA_CONTRACTS.md */

export type AssetKind = "set" | "character" | "prop" | "material";
export type AssetSourceKind = "procedural" | "imported";
export type AudioChannel = "main" | "foley" | "dialog" | "music" | "narration";
export type TransitionKind =
  | "crossfade"
  | "fade_black"
  | "dip_white"
  | "wipe_left"
  | "wipe_right";
export type ShotStatus =
  | "pending"
  | "ready"
  | "dirty"
  | "agent_editing"
  | "rendering"
  | "failed";
export type RenderBackendName = "blender" | "godot";
export type StrokeTool = "pen" | "arrow" | "box" | "circle";
export type JobKind =
  | "agent_annotate"
  | "agent_chat"
  | "agent_author_plugin"
  | "build_asset"
  | "render_shot"
  | "export_mp4"
  | "analyze_audio"
  | "transcribe_voice";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "canceled";
export type PluginEngine = "blender" | "godot";
export type PluginCategory =
  | "camera"
  | "lighting"
  | "grading"
  | "physics"
  | "rigging"
  | "animation"
  | "modeling"
  | "materials"
  | "audio_sync"
  | "vfx";
export type PluginParamType = "float" | "int" | "bool" | "string" | "enum" | "color";

export interface AssetSpec {
  id: string;
  name: string;
  kind: AssetKind;
  script_path: string;
  blend_path?: string | null;
  glb_path?: string | null;
  rigged?: boolean;
  source_kind?: AssetSourceKind;
  content_hash?: string | null;
}

export interface SceneSpec {
  id: string;
  name: string;
  order: number;
  color: string;
  shot_ids: string[];
}

export interface ShotSummary {
  id: string;
  scene_id: string;
  name: string;
  order: number;
  duration_frames: number;
  backend: RenderBackendName;
  script_path: string;
  spec_path: string;
  status: ShotStatus;
  dirty: boolean;
  active_proxy_tier: string;
  proxy_paths: Record<string, string>;
  thumbnails?: Record<string, string[]>;
  content_hash?: string | null;
  render_input_hashes?: Record<string, string>;
  trim_in_frames?: number;
  trim_out_frames?: number;
}

export interface AudioTrackRef {
  id: string;
  name: string;
  wav_path: string;
  analysis_path?: string | null;
  duration_sec?: number | null;
  bpm?: number | null;
  offset_sec?: number;
  volume?: number;
  muted?: boolean;
  channel?: AudioChannel;
  trim_in_sec?: number;
  trim_out_sec?: number;
}

export interface TransitionSpec {
  id: string;
  from_shot_id: string;
  to_shot_id: string;
  kind: TransitionKind;
  duration_frames: number;
  scene_boundary?: boolean;
}

export interface ProjectPreset {
  id: string;
  label: string;
  description: string;
  fps: number;
  default_backend: RenderBackendName;
  active_preview_tier: string;
}

export interface ProjectSpec {
  schema_version: number;
  project_id: string;
  title: string;
  fps: number;
  default_backend: RenderBackendName;
  active_preview_tier: string;
  concept_prompt?: string;
  preset_id?: string | null;
  audio_channels_expanded?: boolean;
  assets: AssetSpec[];
  scenes: SceneSpec[];
  shots: ShotSummary[];
  audio_tracks: AudioTrackRef[];
  transitions?: TransitionSpec[];
}

export interface CameraSpec {
  focal_length_mm: number;
  fstop: number;
  use_dof: boolean;
  movement: string;
  dutch_roll_deg: number;
  focus_object_name?: string | null;
  focus_distance?: number | null;
}

export interface LightingSpec {
  preset: string;
  intensity_scale: number;
  rim_boost: number;
}

export interface GradingSpec {
  view_transform: string;
  look: string;
  exposure: number;
  compositor_preset?: string;
}

export interface GradingPreset {
  id: string;
  label: string;
  description: string;
  look: string;
  exposure: number;
  compositor_preset: string;
}

export interface PluginInvocation {
  plugin_id: string;
  operation_id: string;
  params: Record<string, unknown>;
}

export interface ShotSpec {
  schema_version: number;
  shot_id: string;
  scene_id: string;
  description: string;
  duration_frames: number;
  fps: number;
  asset_refs: string[];
  camera: CameraSpec;
  lighting: LightingSpec;
  grading: GradingSpec;
  plugin_invocations: PluginInvocation[];
}

export interface DrawnStroke {
  tool: StrokeTool;
  color: string;
  width: number;
  points: [number, number][];
}

export interface SelectedPluginRef {
  plugin_id: string;
  operation_id?: string | null;
}

export interface AnnotationPacket {
  schema_version: number;
  annotation_id: string;
  project_id: string;
  target_kind: "shot" | "asset";
  scene_id?: string | null;
  shot_id?: string | null;
  asset_id?: string | null;
  frame_in_shot: number;
  timecode_in_shot_sec: number;
  global_timecode_sec: number;
  instruction_text: string;
  voice_transcript?: string | null;
  drawn_strokes_json: DrawnStroke[];
  clean_frame_path?: string | null;
  annotated_frame_path?: string | null;
  selected_plugins: SelectedPluginRef[];
  author_plugin_request: boolean;
  audio_beat_context?: Record<string, unknown> | null;
  requested_render_tier: string;
  created_at_utc: string;
}

export interface JobRecord {
  id: string;
  kind: JobKind;
  target_key: string;
  status: JobStatus;
  priority: number;
  payload_json: string;
  result_json?: string | null;
  log_path?: string | null;
  progress: number;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface PluginParamSpec {
  type: PluginParamType;
  default: unknown;
  min?: number | null;
  max?: number | null;
  options?: string[] | null;
  description?: string | null;
}

export interface PluginOperationSpec {
  id: string;
  label: string;
  callable: string;
  description: string;
  params: Record<string, PluginParamSpec>;
}

export interface PluginManifest {
  id: string;
  name: string;
  version: string;
  engine: PluginEngine;
  engine_min_version: string;
  categories: PluginCategory[];
  description: string;
  entry_module: string;
  manual_ui_panel: boolean;
  operations: PluginOperationSpec[];
}

export interface AudioEnergyCurve {
  rms: number[];
  bass: number[];
  mid: number[];
  high: number[];
}

export interface AudioAnalysis {
  schema_version: number;
  track_id: string;
  duration_sec: number;
  sample_rate: number;
  bpm: number;
  beats_sec: number[];
  downbeats_sec: number[];
  onsets_sec: number[];
  waveform_peaks: number[];
  energy_curve_24fps: AudioEnergyCurve;
}

export interface ToolStatus {
  path: string;
  available: boolean;
}

export interface HealthResponse {
  status: string;
  app: string;
  milestone: string;
  tools: Record<string, ToolStatus>;
}

export interface RenderTierConfig {
  width: number;
  height: number;
  fps: number;
  engine: string;
  samples: number;
  cycles_device?: string | null;
  adaptive_threshold?: number | null;
  use_denoising: boolean;
  enable_volumetrics: boolean;
  enable_compositor: boolean;
  proxy_gop: number;
}

export interface PluginDiscoveryResponse {
  plugins: PluginManifest[];
  errors: { path: string; error: string }[];
}

export interface ExportItem {
  filename: string;
  rel_path: string;
  size_bytes: number;
  modified_utc: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  job_id?: string | null;
  created_at_utc: string;
}

export interface PluginSmokeTestResult {
  plugin_id: string;
  passed: boolean;
  manual_ui_registered: boolean;
  checked_operations: string[];
  output: string;
  error?: string | null;
}

export interface VoiceStatusResponse {
  available: boolean;
  whisper_cli_path?: string | null;
  whisper_cli_available: boolean;
  whisper_model_path?: string | null;
  whisper_model_available: boolean;
  install_hint: string;
}

export interface VoiceTranscribeResponse {
  succeeded: boolean;
  available: boolean;
  transcript: string;
  engine: string;
  error?: string | null;
  voice_rel_path?: string | null;
}

export type WsJobEvent =
  | { type: "snapshot"; project_id: string; jobs: JobRecord[] }
  | { type: "job_enqueued"; project_id: string; job: JobRecord }
  | { type: "job_started"; project_id: string; job: JobRecord }
  | {
      type: "job_progress";
      project_id: string;
      job_id: string;
      target_key: string;
      progress: number;
      line: string;
      eta_sec?: number | null;
    }
  | { type: "job_finished"; project_id: string; job: JobRecord }
  | {
      type: "asset_updated";
      project_id: string;
      asset_id: string;
      glb_path: string;
      content_hash?: string | null;
    }
  | {
      type: "shot_updated";
      project_id: string;
      shot: ShotSummary;
    }
  | {
      type: "export_ready";
      project_id: string;
      export_path: string;
      probe: Record<string, unknown>;
    }
  | {
      type: "annotation_created";
      project_id: string;
      annotation: AnnotationPacket;
    }
  | {
      type: "chat_message";
      project_id: string;
      message: ChatMessage;
      conversation_id?: string | null;
    }
  | {
      type: "plugins_refreshed";
      project_id: string;
      plugins: PluginManifest[];
      errors: { path: string; error: string }[];
      smoke_results: PluginSmokeTestResult[];
    }
  | {
      type: "audio_updated";
      project_id: string;
      track: AudioTrackRef;
      analysis?: AudioAnalysis | null;
    }
  | {
      type: "audio_deleted";
      project_id: string;
      track_id: string;
    }
  | {
      type: "project_updated";
      project_id: string;
      project: ProjectSpec;
    };
