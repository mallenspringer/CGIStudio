import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Blend,
  Circle,
  Download,
  Film,
  Mic,
  MicOff,
  PanelTopOpen,
  Pause,
  PenLine,
  Pencil,
  Play,
  RefreshCw,
  Scissors,
  Send,
  SkipBack,
  SkipForward,
  Square,
  StepBack,
  StepForward,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import AudioTrackRow from "./AudioTrackRow";
import BreakoutAnnotationToolbar from "./BreakoutAnnotationToolbar";
import { useAnnotationPrefs } from "../hooks/useAnnotationPrefs";
import type {
  AnnotationPacket,
  AudioAnalysis,
  AudioChannel,
  AudioTrackRef,
  DrawnStroke,
  GradingPreset,
  JobRecord,
  PluginManifest,
  ProjectSpec,
  SelectedPluginRef,
  ShotSummary,
  StrokeTool,
  TransitionKind,
  TransitionSpec,
  VoiceStatusResponse,
  VoiceTranscribeResponse,
} from "../contracts";

interface NleViewProps {
  project: ProjectSpec;
  activeTier: string;
  annotations: AnnotationPacket[];
  plugins: PluginManifest[];
  jobs: JobRecord[];
  shotCacheBust: Record<string, string>;
  audioAnalyses: Record<string, AudioAnalysis>;
  voiceStatus: VoiceStatusResponse | null;
  gradingPresets: GradingPreset[];
  onRenderShot: (shotId: string, tier: string, forceRerender?: boolean) => Promise<void>;
  onRenderAll: (tier: string, forceRerender?: boolean) => Promise<void>;
  onApplyGradingPreset: (shotId: string, presetId: string) => Promise<void>;
  onExportMp4: (tier: string) => Promise<void>;
  onUploadAudio: (file: File, channel?: AudioChannel) => Promise<void>;
  onGenerateDemoBeat: () => Promise<void>;
  onToggleAudioMute: (trackId: string, muted: boolean) => Promise<void>;
  onUpdateAudioTrack: (
    trackId: string,
    patch: Partial<Pick<AudioTrackRef, "offset_sec" | "trim_in_sec" | "trim_out_sec" | "channel" | "muted" | "volume">>,
  ) => Promise<void>;
  onCutAudioTrack: (trackId: string, atSec: number) => Promise<void>;
  onDeleteAudioTrack: (trackId: string) => Promise<void>;
  onToggleAudioChannelsExpanded: (expanded: boolean) => Promise<void>;
  onCutShot: (shotId: string, atFrame: number) => Promise<void>;
  onEditShot: (shotId: string, patch: { trim_in_frames?: number; trim_out_frames?: number }) => Promise<void>;
  onReorderShots: (shotIds: string[]) => Promise<void>;
  onDeleteShot: (shotId: string) => Promise<void>;
  onUpsertTransition: (
    fromShotId: string,
    toShotId: string,
    kind: TransitionKind,
    durationFrames: number,
  ) => Promise<void>;
  onDeleteTransition: (transitionId: string) => Promise<void>;
  onNotify: (msg: string) => void;
}

const STROKE_COLORS = ["#ef4444", "#f59e0b", "#06b6d4", "#f8fafc"];

function formatTimecode(sec: number, fps: number): string {
  const clamped = Math.max(0, sec);
  const totalFrames = Math.floor(clamped * fps + 0.0001);
  const ff = totalFrames % fps;
  const totalSecs = Math.floor(totalFrames / fps);
  const ss = totalSecs % 60;
  const mm = Math.floor(totalSecs / 60);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(mm)}:${pad(ss)}:${pad(ff)}`;
}

function drawStrokes(
  canvas: HTMLCanvasElement | null,
  list: DrawnStroke[],
  active: DrawnStroke | null = null,
) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const all = active ? [...list, active] : list;
  for (const s of all) {
    if (s.points.length === 0) continue;
    ctx.strokeStyle = s.color;
    ctx.fillStyle = s.color;
    ctx.lineWidth = s.width;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    if (s.tool === "pen") {
      ctx.beginPath();
      ctx.moveTo(s.points[0][0] * w, s.points[0][1] * h);
      for (let i = 1; i < s.points.length; i++) {
        ctx.lineTo(s.points[i][0] * w, s.points[i][1] * h);
      }
      ctx.stroke();
    } else if (s.tool === "arrow") {
      const x0 = s.points[0][0] * w;
      const y0 = s.points[0][1] * h;
      const last = s.points[s.points.length - 1];
      const x1 = last[0] * w;
      const y1 = last[1] * h;
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();
      const angle = Math.atan2(y1 - y0, x1 - x0);
      const head = Math.max(12, s.width * 4);
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x1 - head * Math.cos(angle - Math.PI / 6), y1 - head * Math.sin(angle - Math.PI / 6));
      ctx.lineTo(x1 - head * Math.cos(angle + Math.PI / 6), y1 - head * Math.sin(angle + Math.PI / 6));
      ctx.closePath();
      ctx.fill();
    } else if (s.tool === "box") {
      const x0 = s.points[0][0] * w;
      const y0 = s.points[0][1] * h;
      const last = s.points[s.points.length - 1];
      ctx.strokeRect(x0, y0, last[0] * w - x0, last[1] * h - y0);
    } else if (s.tool === "circle") {
      const x0 = s.points[0][0] * w;
      const y0 = s.points[0][1] * h;
      const last = s.points[s.points.length - 1];
      const cx = (x0 + last[0] * w) / 2;
      const cy = (y0 + last[1] * h) / 2;
      ctx.beginPath();
      ctx.ellipse(cx, cy, Math.abs(last[0] * w - x0) / 2, Math.abs(last[1] * h - y0) / 2, 0, 0, Math.PI * 2);
      ctx.stroke();
    }
  }
}

export default function NleView({
  project,
  activeTier,
  annotations,
  plugins,
  jobs,
  shotCacheBust,
  audioAnalyses,
  voiceStatus,
  gradingPresets,
  onRenderShot,
  onRenderAll,
  onApplyGradingPreset,
  onExportMp4,
  onUploadAudio,
  onGenerateDemoBeat,
  onToggleAudioMute,
  onUpdateAudioTrack,
  onCutAudioTrack,
  onDeleteAudioTrack,
  onToggleAudioChannelsExpanded,
  onCutShot,
  onEditShot,
  onReorderShots,
  onDeleteShot,
  onUpsertTransition,
  onDeleteTransition,
  onNotify,
}: NleViewProps) {
  const orderedShots = useMemo(
    () => [...project.shots].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id)),
    [project.shots],
  );

  const shotOffsets = useMemo(() => {
    let acc = 0;
    const map = new Map<string, { startFrame: number; startSec: number; durationSec: number; effFrames: number }>();
    for (const s of orderedShots) {
      const effFrames = Math.max(1, s.duration_frames - (s.trim_in_frames ?? 0) - (s.trim_out_frames ?? 0));
      const durationSec = effFrames / project.fps;
      map.set(s.id, { startFrame: acc, startSec: acc / project.fps, durationSec, effFrames });
      acc += effFrames;
    }
    return { map, totalFrames: Math.max(1, acc), totalSec: Math.max(1 / project.fps, acc / project.fps) };
  }, [orderedShots, project.fps]);

  const [selectedShotId, setSelectedShotId] = useState<string>(orderedShots[0]?.id ?? "");
  const [playing, setPlaying] = useState(false);
  const [displayGlobalSec, setDisplayGlobalSec] = useState(0);

  // Persistent annotation preferences (Brush default, draggable breakout toolbar)
  const { prefs, setTool, setColor, setCustomColor, setBreakoutOpen, setBreakoutPos } =
    useAnnotationPrefs();
  const { tool, color, customColor, breakoutOpen, breakoutPos } = prefs;

  // Annotation overlay state
  const [annotating, setAnnotating] = useState(false);
  const [viewingAnnotation, setViewingAnnotation] = useState<AnnotationPacket | null>(null);
  const [strokes, setStrokes] = useState<DrawnStroke[]>([]);
  const [instruction, setInstruction] = useState("");
  const [selectedPluginIds, setSelectedPluginIds] = useState<string[]>([]);
  const [authorPlugin, setAuthorPlugin] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recordingSec, setRecordingSec] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [voiceTranscript, setVoiceTranscript] = useState<string | null>(null);
  const [voiceRelPath, setVoiceRelPath] = useState<string | null>(null);
  const [forceRerender, setForceRerender] = useState(false);

  // Editorial: drag-to-reorder, trim preview, transition placement/selection
  const [dragShotId, setDragShotId] = useState<string | null>(null);
  const [transitionMode, setTransitionMode] = useState(false);
  const [selectedTransitionId, setSelectedTransitionId] = useState<string | null>(null);
  const [transitionDrag, setTransitionDrag] = useState<{
    fromId: string;
    toId: string;
    frames: number;
  } | null>(null);
  const [shotTrimPreview, setShotTrimPreview] = useState<{
    id: string;
    trim_in_frames: number;
    trim_out_frames: number;
  } | null>(null);
  const shotsRowRef = useRef<HTMLDivElement | null>(null);

  const selectedTransition: TransitionSpec | null = useMemo(
    () => (project.transitions ?? []).find((t) => t.id === selectedTransitionId) ?? null,
    [project.transitions, selectedTransitionId],
  );

  const startShotTrim = (
    e: React.PointerEvent,
    shot: ShotSummary,
    side: "in" | "out",
  ) => {
    e.stopPropagation();
    const row = shotsRowRef.current;
    if (!row) return;
    const rowW = Math.max(1, row.getBoundingClientRect().width);
    const startX = e.clientX;
    const initIn = shot.trim_in_frames ?? 0;
    const initOut = shot.trim_out_frames ?? 0;
    const onMove = (ev: PointerEvent) => {
      const dFrames = Math.round(((ev.clientX - startX) / rowW) * shotOffsets.totalFrames);
      if (side === "in") {
        const nextIn = Math.max(0, Math.min(shot.duration_frames - initOut - 2, initIn + dFrames));
        setShotTrimPreview({ id: shot.id, trim_in_frames: nextIn, trim_out_frames: initOut });
      } else {
        const nextOut = Math.max(0, Math.min(shot.duration_frames - initIn - 2, initOut - dFrames));
        setShotTrimPreview({ id: shot.id, trim_in_frames: initIn, trim_out_frames: nextOut });
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      setShotTrimPreview((cur) => {
        if (cur && cur.id === shot.id) {
          void onEditShot(shot.id, {
            trim_in_frames: cur.trim_in_frames,
            trim_out_frames: cur.trim_out_frames,
          });
        }
        return null;
      });
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const startTransitionDrag = (
    e: React.PointerEvent,
    fromShot: ShotSummary,
    toShot: ShotSummary,
    initialFrames: number,
  ) => {
    e.stopPropagation();
    const row = shotsRowRef.current;
    if (!row) return;
    const rowW = Math.max(1, row.getBoundingClientRect().width);
    const startX = e.clientX;
    let latestFrames = initialFrames;
    setTransitionDrag({ fromId: fromShot.id, toId: toShot.id, frames: latestFrames });
    const onMove = (ev: PointerEvent) => {
      const dFrames = Math.round((Math.abs(ev.clientX - startX) / rowW) * shotOffsets.totalFrames * 2);
      latestFrames = Math.max(2, Math.min(96, initialFrames + dFrames));
      setTransitionDrag({ fromId: fromShot.id, toId: toShot.id, frames: latestFrames });
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      setTransitionDrag(null);
      void onUpsertTransition(fromShot.id, toShot.id, "crossfade", latestFrames);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const playheadRef = useRef<HTMLDivElement | null>(null);
  const globalSecRef = useRef(0);
  const autoAdvanceRef = useRef(false);
  const activeStrokeRef = useRef<DrawnStroke | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const recordedChunksRef = useRef<Blob[]>([]);
  const recordTimerRef = useRef<number | null>(null);
  const speechRecRef = useRef<{ stop: () => void } | null>(null);
  const speechDraftRef = useRef<string>("");

  const primaryAudioTrack = useMemo(
    () => project.audio_tracks.find((t) => !t.muted) ?? null,
    [project.audio_tracks],
  );
  const primaryAudioSrc = useMemo(() => {
    if (!primaryAudioTrack) return null;
    return `/api/projects/${project.project_id}/files/${primaryAudioTrack.wav_path}`;
  }, [project.project_id, primaryAudioTrack]);

  useEffect(() => {
    if (audioRef.current && primaryAudioTrack) {
      audioRef.current.volume = Math.max(0, Math.min(1, primaryAudioTrack.volume ?? 1));
    }
  }, [primaryAudioTrack]);

  const syncAudioToGlobal = useCallback(
    (gSec: number, shouldPlay?: boolean) => {
      const audio = audioRef.current;
      if (!audio || !primaryAudioTrack) return;
      const target = Math.max(0, gSec - (primaryAudioTrack.offset_sec ?? 0));
      if (Math.abs(audio.currentTime - target) > 0.08) {
        try {
          audio.currentTime = target;
        } catch {
          // Ignore seek before metadata loaded
        }
      }
      if (shouldPlay === true) {
        void audio.play().catch(() => {});
      } else if (shouldPlay === false) {
        audio.pause();
      }
    },
    [primaryAudioTrack],
  );

  useEffect(() => {
    return () => {
      if (recordTimerRef.current !== null) window.clearInterval(recordTimerRef.current);
      if (mediaStreamRef.current) {
        for (const t of mediaStreamRef.current.getTracks()) t.stop();
      }
      try {
        speechRecRef.current?.stop();
      } catch {
        // ignore
      }
    };
  }, []);

  const selectedShot: ShotSummary | null =
    orderedShots.find((s) => s.id === selectedShotId) ?? orderedShots[0] ?? null;

  useEffect(() => {
    if (!orderedShots.some((s) => s.id === selectedShotId) && orderedShots.length > 0) {
      setSelectedShotId(orderedShots[0].id);
    }
  }, [orderedShots, selectedShotId]);

  const activeProxyPath = useMemo(() => {
    if (!selectedShot) return null;
    return (
      selectedShot.proxy_paths[activeTier] ??
      selectedShot.proxy_paths[selectedShot.active_proxy_tier] ??
      null
    );
  }, [selectedShot, activeTier]);

  const videoSrc = useMemo(() => {
    if (!selectedShot || !activeProxyPath) return null;
    const v = shotCacheBust[selectedShot.id] ?? selectedShot.content_hash ?? "0";
    return `/api/projects/${project.project_id}/files/${activeProxyPath}?v=${encodeURIComponent(v)}`;
  }, [project.project_id, selectedShot, activeProxyPath, shotCacheBust]);

  const runningProgressByShot = useMemo(() => {
    const m = new Map<string, number>();
    for (const j of jobs) {
      if (j.kind === "render_shot" && j.status === "running" && j.target_key.startsWith("shot:")) {
        m.set(j.target_key.slice(5), j.progress);
      }
    }
    return m;
  }, [jobs]);

  // Keep overlay canvas pixel dimensions synced with rendered video box
  const syncCanvasSize = useCallback(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    const rect = video.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      canvas.width = Math.round(rect.width);
      canvas.height = Math.round(rect.height);
      drawStrokes(
        canvas,
        viewingAnnotation ? viewingAnnotation.drawn_strokes_json : strokes,
        activeStrokeRef.current,
      );
    }
  }, [strokes, viewingAnnotation]);

  useEffect(() => {
    syncCanvasSize();
    window.addEventListener("resize", syncCanvasSize);
    return () => window.removeEventListener("resize", syncCanvasSize);
  }, [syncCanvasSize]);

  useEffect(() => {
    drawStrokes(
      canvasRef.current,
      viewingAnnotation ? viewingAnnotation.drawn_strokes_json : strokes,
      null,
    );
  }, [strokes, annotating, viewingAnnotation]);

  // 60 FPS DOM playhead update
  useEffect(() => {
    let rafId = 0;
    let lastUiSync = 0;
    const tick = (now: number) => {
      const video = videoRef.current;
      if (video && selectedShot) {
        const meta = shotOffsets.map.get(selectedShot.id);
        if (meta) {
          const gSec = meta.startSec + (Number.isFinite(video.currentTime) ? video.currentTime : 0);
          globalSecRef.current = gSec;
          if (playheadRef.current) {
            const pct = Math.max(0, Math.min(100, (gSec / shotOffsets.totalSec) * 100));
            playheadRef.current.style.left = `calc(76px + (100% - 76px) * ${pct / 100})`;
          }
          if (now - lastUiSync > 90) {
            lastUiSync = now;
            setDisplayGlobalSec(gSec);
          }
        }
      }
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [selectedShot, shotOffsets]);

  const togglePlay = useCallback(() => {
    const video = videoRef.current;
    if (!video || !videoSrc) return;
    if (video.paused) {
      setAnnotating(false);
      setViewingAnnotation(null);
      void video.play();
      syncAudioToGlobal(globalSecRef.current, true);
      setPlaying(true);
    } else {
      video.pause();
      audioRef.current?.pause();
      setPlaying(false);
    }
  }, [videoSrc, syncAudioToGlobal]);

  const enterAnnotateMode = useCallback(() => {
    const next = !annotating;
    setViewingAnnotation(null);
    if (next && videoRef.current && !videoRef.current.paused) {
      videoRef.current.pause();
      audioRef.current?.pause();
      setPlaying(false);
    }
    setAnnotating(next);
    requestAnimationFrame(syncCanvasSize);
  }, [annotating, syncCanvasSize]);

  const stepFrames = useCallback(
    (delta: number) => {
      const video = videoRef.current;
      if (!video) return;
      video.pause();
      audioRef.current?.pause();
      setPlaying(false);
      setViewingAnnotation(null);
      const next = Math.max(0, Math.min(video.duration || 999, video.currentTime + delta / project.fps));
      video.currentTime = next;
      const meta = selectedShot ? shotOffsets.map.get(selectedShot.id) : null;
      if (meta) syncAudioToGlobal(meta.startSec + next, false);
    },
    [project.fps, selectedShot, shotOffsets, syncAudioToGlobal],
  );

  const jumpShot = useCallback(
    (dir: -1 | 1) => {
      if (!selectedShot) return;
      const idx = orderedShots.findIndex((s) => s.id === selectedShot.id);
      const nextIdx = Math.max(0, Math.min(orderedShots.length - 1, idx + dir));
      const nextShot = orderedShots[nextIdx];
      setViewingAnnotation(null);
      setSelectedShotId(nextShot.id);
      const meta = shotOffsets.map.get(nextShot.id);
      if (meta) syncAudioToGlobal(meta.startSec, playing);
      autoAdvanceRef.current = playing;
    },
    [orderedShots, selectedShot, playing, shotOffsets, syncAudioToGlobal],
  );

  const seekGlobalTime = useCallback(
    (targetGlobalSec: number) => {
      const clamped = Math.max(0, Math.min(shotOffsets.totalSec, targetGlobalSec));
      syncAudioToGlobal(clamped, playing);
      for (const s of orderedShots) {
        const meta = shotOffsets.map.get(s.id);
        if (!meta) continue;
        if (clamped >= meta.startSec && clamped <= meta.startSec + meta.durationSec) {
          const localSec = clamped - meta.startSec;
          setSelectedShotId(s.id);
          requestAnimationFrame(() => {
            if (videoRef.current) {
              videoRef.current.currentTime = localSec;
            }
          });
          break;
        }
      }
    },
    [orderedShots, shotOffsets, playing, syncAudioToGlobal],
  );

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.code === "Space") {
        e.preventDefault();
        togglePlay();
      } else if (e.code === "ArrowLeft") {
        e.preventDefault();
        stepFrames(-1);
      } else if (e.code === "ArrowRight") {
        e.preventDefault();
        stepFrames(1);
      } else if (e.code === "ArrowUp") {
        e.preventDefault();
        jumpShot(-1);
      } else if (e.code === "ArrowDown") {
        e.preventDefault();
        jumpShot(1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [togglePlay, stepFrames, jumpShot]);

  const handleVideoEnded = () => {
    if (!selectedShot) return;
    const idx = orderedShots.findIndex((s) => s.id === selectedShot.id);
    if (idx >= 0 && idx + 1 < orderedShots.length) {
      autoAdvanceRef.current = true;
      setSelectedShotId(orderedShots[idx + 1].id);
    } else {
      audioRef.current?.pause();
      setPlaying(false);
    }
  };

  const handleVideoLoaded = () => {
    syncCanvasSize();
    const video = videoRef.current;
    if (!video) return;
    if (autoAdvanceRef.current) {
      autoAdvanceRef.current = false;
      void video.play();
      const meta = selectedShot ? shotOffsets.map.get(selectedShot.id) : null;
      if (meta) syncAudioToGlobal(meta.startSec + (video.currentTime || 0), true);
      setPlaying(true);
    }
  };

  const toNormPoint = (e: React.PointerEvent<HTMLCanvasElement>): [number, number] => {
    const rect = e.currentTarget.getBoundingClientRect();
    return [
      Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width))),
      Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height))),
    ];
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!annotating) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    activeStrokeRef.current = { tool, color, width: 3.5, points: [toNormPoint(e)] };
    drawStrokes(canvasRef.current, strokes, activeStrokeRef.current);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!annotating || !activeStrokeRef.current) return;
    const p = toNormPoint(e);
    const cur = activeStrokeRef.current;
    if (cur.tool === "pen") cur.points.push(p);
    else cur.points = [cur.points[0], p];
    drawStrokes(canvasRef.current, strokes, cur);
  };

  const handlePointerUp = () => {
    if (!activeStrokeRef.current) return;
    const finished = activeStrokeRef.current;
    activeStrokeRef.current = null;
    setStrokes((prev) => [...prev, finished]);
  };

  const currentShotMeta = selectedShot ? shotOffsets.map.get(selectedShot.id) : null;
  const localSec = videoRef.current?.currentTime ?? 0;
  const localFrame = currentShotMeta
    ? Math.max(0, Math.floor((displayGlobalSec - currentShotMeta.startSec) * project.fps + 0.0001))
    : 0;

  const handleToggleVoiceRecord = async () => {
    if (recording) {
      mediaRecorderRef.current?.stop();
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      onNotify("Voice recording is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      recordedChunksRef.current = [];
      speechDraftRef.current = "";

      // Optional browser SpeechRecognition fallback when local whisper.cpp is not yet installed
      if (voiceStatus && !voiceStatus.available) {
        const w = window as unknown as {
          SpeechRecognition?: new () => {
            continuous: boolean;
            interimResults: boolean;
            lang: string;
            onresult: ((ev: { results: ArrayLike<{ 0: { transcript: string } }> }) => void) | null;
            start: () => void;
            stop: () => void;
          };
          webkitSpeechRecognition?: new () => {
            continuous: boolean;
            interimResults: boolean;
            lang: string;
            onresult: ((ev: { results: ArrayLike<{ 0: { transcript: string } }> }) => void) | null;
            start: () => void;
            stop: () => void;
          };
        };
        const SpeechCtor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
        if (SpeechCtor) {
          try {
            const rec = new SpeechCtor();
            rec.continuous = true;
            rec.interimResults = true;
            rec.lang = "en-US";
            rec.onresult = (ev) => {
              let full = "";
              for (let i = 0; i < ev.results.length; i++) {
                full += ev.results[i][0].transcript + " ";
              }
              speechDraftRef.current = full.trim();
            };
            rec.start();
            speechRecRef.current = rec;
          } catch {
            speechRecRef.current = null;
          }
        }
      }

      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) recordedChunksRef.current.push(ev.data);
      };
      recorder.onstop = async () => {
        if (recordTimerRef.current !== null) {
          window.clearInterval(recordTimerRef.current);
          recordTimerRef.current = null;
        }
        try {
          speechRecRef.current?.stop();
        } catch {
          // ignore
        }
        speechRecRef.current = null;
        for (const t of stream.getTracks()) t.stop();
        mediaStreamRef.current = null;
        setRecording(false);
        setRecordingSec(0);

        const blob = new Blob(recordedChunksRef.current, { type: recorder.mimeType || "audio/webm" });
        if (blob.size === 0) return;

        setTranscribing(true);
        try {
          const form = new FormData();
          form.append("file", blob, "voice_note.webm");
          const res = await fetch(`/api/projects/${project.project_id}/voice/transcribe`, {
            method: "POST",
            body: form,
          });
          if (!res.ok) throw new Error(await res.text());
          const body = (await res.json()) as VoiceTranscribeResponse;
          if (body.voice_rel_path) setVoiceRelPath(body.voice_rel_path);
          if (body.succeeded && body.transcript.trim()) {
            const text = body.transcript.trim();
            setVoiceTranscript(text);
            setInstruction((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
            onNotify(`Transcribed via ${body.engine}.`);
          } else if (speechDraftRef.current.trim()) {
            const text = speechDraftRef.current.trim();
            setVoiceTranscript(text);
            setInstruction((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
            onNotify("Used browser speech draft. Install local whisper.cpp with tools/install_whisper.ps1.");
          } else {
            onNotify(body.error || "whisper.cpp not installed. Run tools/install_whisper.ps1.");
          }
        } catch (err) {
          onNotify(`Voice transcription failed: ${err instanceof Error ? err.message : String(err)}`);
        } finally {
          setTranscribing(false);
        }
      };

      recorder.start();
      setRecording(true);
      setRecordingSec(0);
      recordTimerRef.current = window.setInterval(() => {
        setRecordingSec((s) => s + 1);
      }, 1000);
    } catch (err) {
      onNotify(`Microphone access failed: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleQueueAnnotation = async () => {
    if (!selectedShot) return;
    setSubmitting(true);
    try {
      const selectedPlugins: SelectedPluginRef[] = selectedPluginIds.map((id) => ({ plugin_id: id }));
      const frameInShot = Math.max(
        0,
        Math.min(selectedShot.duration_frames - 1, Math.round(localSec * project.fps)),
      );
      const timecodeInShot = frameInShot / project.fps;
      const globalTc = (currentShotMeta?.startSec ?? 0) + timecodeInShot;

      const res = await fetch(`/api/projects/${project.project_id}/annotations`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scene_id: selectedShot.scene_id,
          shot_id: selectedShot.id,
          frame_in_shot: frameInShot,
          timecode_in_shot_sec: timecodeInShot,
          global_timecode_sec: globalTc,
          instruction_text: instruction.trim(),
          drawn_strokes_json: strokes,
          selected_plugins: selectedPlugins,
          author_plugin_request: authorPlugin,
          requested_render_tier: activeTier,
          auto_render: true,
          voice_transcript: voiceTranscript,
          voice_rel_path: voiceRelPath,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      setStrokes([]);
      setInstruction("");
      setVoiceTranscript(null);
      setVoiceRelPath(null);
      setAuthorPlugin(false);
      setAnnotating(false);
      onNotify(`Queued annotation on ${selectedShot.id} (frame ${frameInShot}). Keep scrubbing!`);
    } catch (err) {
      onNotify(`Annotation failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col bg-zinc-950">
      {primaryAudioSrc && <audio ref={audioRef} src={primaryAudioSrc} preload="auto" className="hidden" />}
      {/* Main Video Stage + Overlay */}
      <div className="relative flex min-h-0 flex-1 items-center justify-center bg-black p-4">
        {videoSrc ? (
          <div className="relative inline-flex max-h-full max-w-full items-center justify-center">
            <video
              key={videoSrc}
              ref={videoRef}
              src={videoSrc}
              onEnded={handleVideoEnded}
              onLoadedData={handleVideoLoaded}
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
              className="max-h-full max-w-full rounded border border-zinc-800 shadow-2xl"
            />
            <canvas
              ref={canvasRef}
              className={`absolute inset-0 h-full w-full ${
                annotating ? "pointer-events-auto cursor-crosshair" : "pointer-events-none"
              }`}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
            />
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 rounded-lg border border-zinc-800 bg-zinc-900/70 px-6 py-5 text-center text-xs text-zinc-300">
            <Film className="h-8 w-8 text-amber-400" />
            <div>
              {selectedShot ? (
                <>
                  No rendered proxy yet for <span className="font-semibold">{selectedShot.name}</span>.
                </>
              ) : (
                "No shots in this project yet."
              )}
            </div>
            {selectedShot && (
              <button
                type="button"
                onClick={() => void onRenderShot(selectedShot.id, activeTier)}
                className="rounded bg-amber-500 px-3 py-1.5 font-medium text-zinc-950 hover:bg-amber-400"
              >
                Render {selectedShot.id} ({activeTier})
              </button>
            )}
          </div>
        )}

        {selectedShot && (
          <div className="pointer-events-none absolute left-4 top-3 rounded bg-zinc-950/80 px-2.5 py-1 font-mono text-[11px] text-zinc-200">
            {selectedShot.name} · Fr {localFrame}/{selectedShot.duration_frames}
          </div>
        )}

        {/* Floating draggable breakout toolbar (upper-right by default) */}
        {breakoutOpen && (
          <BreakoutAnnotationToolbar
            tool={tool}
            color={color}
            customColor={customColor}
            position={breakoutPos}
            recording={recording}
            recordingSec={recordingSec}
            transcribing={transcribing}
            onSelectTool={(t) => {
              setTool(t);
              if (!annotating && videoSrc) {
                enterAnnotateMode();
              }
            }}
            onSelectColor={setColor}
            onPickCustomColor={setCustomColor}
            onToggleVoiceRecord={() => void handleToggleVoiceRecord()}
            onUndo={() => setStrokes((s) => s.slice(0, -1))}
            onClear={() => setStrokes([])}
            onMove={setBreakoutPos}
            onClose={() => setBreakoutOpen(false)}
          />
        )}

        {/* Saved Pin Banner */}
        {viewingAnnotation && !annotating && (
          <div className="absolute inset-x-4 top-3 mx-auto flex max-w-xl items-center justify-between gap-3 rounded border border-red-500/60 bg-zinc-950/90 px-3 py-2 text-xs text-zinc-100 shadow-xl">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-red-300">
                <span>
                  {viewingAnnotation.shot_id} · Fr {viewingAnnotation.frame_in_shot}
                </span>
                {viewingAnnotation.audio_beat_context && (
                  <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[9px] text-amber-200">
                    {String(viewingAnnotation.audio_beat_context.bpm ?? "")} BPM · Beat Fr{" "}
                    {String(viewingAnnotation.audio_beat_context.nearest_beat_frame_in_shot ?? "?")}
                  </span>
                )}
              </div>
              <div className="truncate">{viewingAnnotation.instruction_text || "(drawn markup only)"}</div>
              {viewingAnnotation.voice_transcript && (
                <div className="truncate font-mono text-[10px] text-cyan-300">
                  Mic: {viewingAnnotation.voice_transcript}
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={() => setViewingAnnotation(null)}
              className="rounded border border-zinc-700 p-1 hover:bg-zinc-800"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Annotation Composer Drawer */}
        {annotating && selectedShot && (
          <div className="absolute inset-x-4 bottom-3 z-30 rounded-lg border border-zinc-700 bg-zinc-900/95 p-3 shadow-2xl backdrop-blur">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
              {(
                [
                  ["pen", Pencil],
                  ["arrow", ArrowRight],
                  ["box", Square],
                  ["circle", Circle],
                ] as [StrokeTool, typeof Pencil][]
              ).map(([id, Icon]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setTool(id)}
                  className={`flex items-center gap-1 rounded border px-2 py-1 capitalize ${
                    tool === id ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-300"
                  }`}
                >
                  <Icon className="h-3 w-3" /> {id}
                </button>
              ))}
              <div className="flex items-center gap-1 pl-1">
                {STROKE_COLORS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setColor(c)}
                    className={`h-4 w-4 rounded-full border ${color === c ? "scale-110 border-white" : "border-zinc-700"}`}
                    style={{ backgroundColor: c }}
                  />
                ))}
              </div>
              <button
                type="button"
                onClick={() => setBreakoutOpen(!breakoutOpen)}
                className={`ml-auto flex items-center gap-1 rounded border px-2 py-1 text-[11px] ${
                  breakoutOpen
                    ? "border-amber-400 bg-amber-500/20 text-amber-200"
                    : "border-zinc-700 text-zinc-300 hover:bg-zinc-800"
                }`}
                title="Open floating draggable breakout toolbar"
              >
                <PanelTopOpen className="h-3 w-3" /> Breakout
              </button>
              <button
                type="button"
                onClick={() => setStrokes((s) => s.slice(0, -1))}
                className="rounded border border-zinc-700 p-1 text-zinc-300 hover:bg-zinc-800"
                title="Undo stroke"
              >
                <Undo2 className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setStrokes([])}
                className="rounded border border-zinc-700 p-1 text-zinc-300 hover:bg-zinc-800"
                title="Clear strokes"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                disabled={transcribing}
                onClick={() => void handleToggleVoiceRecord()}
                className={`flex shrink-0 items-center gap-1 rounded border px-2.5 py-1.5 text-xs font-medium ${
                  recording
                    ? "animate-pulse border-red-400 bg-red-600 text-white"
                    : "border-zinc-700 bg-zinc-800 text-zinc-200 hover:bg-zinc-700"
                } disabled:opacity-50`}
                title={
                  voiceStatus?.available
                    ? "Record local voice note (whisper.cpp)"
                    : "Record voice note (uses browser draft until tools/install_whisper.ps1 is run)"
                }
              >
                {recording ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5 text-cyan-300" />}
                {recording
                  ? `00:${String(recordingSec).padStart(2, "0")}`
                  : transcribing
                    ? "..."
                    : "Voice"}
              </button>
              <input
                type="text"
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void handleQueueAnnotation();
                  }
                }}
                placeholder="Direct the agent (lens, lighting, blocking, motion, AgX grade)..."
                className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100"
              />
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleQueueAnnotation()}
                className="flex items-center gap-1.5 rounded bg-amber-500 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                Queue Note
              </button>
            </div>
            {(voiceTranscript || voiceRelPath) && (
              <div className="mt-1.5 flex items-center gap-2 rounded border border-cyan-500/40 bg-cyan-950/40 px-2 py-1 text-[10px] text-cyan-200">
                <Mic className="h-3 w-3 shrink-0" />
                <span className="truncate">
                  Voice note attached: {voiceTranscript ?? "(audio saved, no transcript)"}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setVoiceTranscript(null);
                    setVoiceRelPath(null);
                  }}
                  className="ml-auto rounded p-0.5 hover:bg-cyan-900/60"
                  title="Remove voice note"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}

            <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="text-zinc-500">Plugins:</span>
              {plugins.map((pl) => {
                const active = selectedPluginIds.includes(pl.id);
                return (
                  <button
                    key={pl.id}
                    type="button"
                    onClick={() =>
                      setSelectedPluginIds((prev) =>
                        active ? prev.filter((x) => x !== pl.id) : [...prev, pl.id],
                      )
                    }
                    className={`rounded border px-2 py-0.5 font-mono text-[10px] ${
                      active ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-400"
                    }`}
                  >
                    {pl.id}
                  </button>
                );
              })}
              <label className="ml-auto flex items-center gap-1.5 text-zinc-400">
                <input
                  type="checkbox"
                  checked={authorPlugin}
                  onChange={(e) => setAuthorPlugin(e.target.checked)}
                />
                Also author/revise plugin
              </label>
            </div>
          </div>
        )}
      </div>

      {/* Transport Bar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-y border-zinc-800 bg-zinc-900 px-3 py-2 text-xs">
        <div className="flex items-center gap-1.5">
          <button type="button" onClick={() => jumpShot(-1)} className="rounded border border-zinc-700 bg-zinc-800 p-1.5 hover:bg-zinc-700" title="Prev Shot (Up)">
            <SkipBack className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => stepFrames(-1)} className="rounded border border-zinc-700 bg-zinc-800 p-1.5 hover:bg-zinc-700" title="Step Back 1f (Left)">
            <StepBack className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={togglePlay} className="rounded bg-amber-500 p-1.5 text-zinc-950 hover:bg-amber-400" title="Play/Pause (Space)">
            {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
          </button>
          <button type="button" onClick={() => stepFrames(1)} className="rounded border border-zinc-700 bg-zinc-800 p-1.5 hover:bg-zinc-700" title="Step Forward 1f (Right)">
            <StepForward className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => jumpShot(1)} className="rounded border border-zinc-700 bg-zinc-800 p-1.5 hover:bg-zinc-700" title="Next Shot (Down)">
            <SkipForward className="h-3.5 w-3.5" />
          </button>
          <span className="ml-2 font-mono text-xs text-amber-300">
            {formatTimecode(displayGlobalSec, project.fps)}
          </span>
          <span className="font-mono text-[11px] text-zinc-500">
            / {formatTimecode(shotOffsets.totalSec, project.fps)}
          </span>
        </div>

        <div className="flex items-center gap-2">
          {selectedShot && videoSrc && (
            <button
              type="button"
              onClick={enterAnnotateMode}
              className={`flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                annotating ? "bg-red-500 text-white" : "bg-amber-500 text-zinc-950 hover:bg-amber-400"
              }`}
            >
              <PenLine className="h-3 w-3" />
              {annotating ? "Cancel Annotate" : "Annotate Frame"}
            </button>
          )}
          <button
            type="button"
            onClick={() => setBreakoutOpen(!breakoutOpen)}
            className={`flex items-center gap-1 rounded border px-2 py-1 font-medium ${
              breakoutOpen
                ? "border-amber-400 bg-amber-500/20 text-amber-200"
                : "border-zinc-700 bg-zinc-800 text-zinc-200 hover:bg-zinc-700"
            }`}
            title="Show/hide draggable breakout annotation toolbar"
          >
            <PanelTopOpen className="h-3 w-3" /> Bar
          </button>
          {selectedShot && (
            <>
              <button
                type="button"
                onClick={() => void onCutShot(selectedShot.id, Math.max(1, localFrame))}
                className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2 py-1 hover:bg-zinc-700"
                title="Cut selected shot at current playhead frame"
              >
                <Scissors className="h-3 w-3 text-cyan-300" /> Cut
              </button>
              <button
                type="button"
                onClick={() => setTransitionMode((v) => !v)}
                className={`flex items-center gap-1 rounded border px-2 py-1 ${
                  transitionMode
                    ? "border-violet-400 bg-violet-500/25 text-violet-100"
                    : "border-zinc-700 bg-zinc-800 text-zinc-200 hover:bg-zinc-700"
                }`}
                title="Click & drag across a shot/scene boundary to add a transition"
              >
                <Blend className="h-3 w-3 text-violet-300" /> Transition
              </button>
              {orderedShots.length > 1 && (
                <button
                  type="button"
                  onClick={() => void onDeleteShot(selectedShot.id)}
                  className="rounded border border-zinc-700 bg-zinc-800 p-1 text-zinc-400 hover:bg-red-950 hover:text-red-300"
                  title="Delete selected shot from timeline"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </>
          )}
          {selectedShot && gradingPresets.length > 0 && (
            <select
              aria-label="AgX Grading Preset"
              defaultValue=""
              onChange={(e) => {
                const pid = e.target.value;
                if (pid) {
                  void onApplyGradingPreset(selectedShot.id, pid);
                  e.target.value = "";
                }
              }}
              className="rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200"
              title="Apply AgX + Blender 5.2 compositor grading preset to active shot"
            >
              <option value="" disabled>
                Grade…
              </option>
              {gradingPresets.map((gp) => (
                <option key={gp.id} value={gp.id}>
                  {gp.label}
                </option>
              ))}
            </select>
          )}
          {selectedShot && (
            <button
              type="button"
              onClick={() => void onRenderShot(selectedShot.id, activeTier, forceRerender)}
              className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 hover:bg-zinc-700"
            >
              <RefreshCw className="h-3 w-3 text-amber-400" />
              Render Shot
            </button>
          )}
          <button
            type="button"
            onClick={() => void onRenderAll(activeTier, forceRerender)}
            className="rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 hover:bg-zinc-700"
          >
            Render All ({activeTier})
          </button>
          <label
            className="flex cursor-pointer items-center gap-1 text-[11px] text-zinc-400"
            title="Bypass content-hash cache and re-render all frames from scratch"
          >
            <input
              type="checkbox"
              checked={forceRerender}
              onChange={(e) => setForceRerender(e.target.checked)}
            />
            Force
          </label>
          <button
            type="button"
            onClick={() => void onExportMp4(activeTier)}
            className="flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 font-medium text-white hover:bg-emerald-500"
          >
            <Download className="h-3 w-3" />
            Export MP4
          </button>
        </div>
      </div>

      {/* Multi-Row Timeline */}
      <div className="shrink-0 overflow-x-auto bg-zinc-950 p-3">
        <div className="relative min-w-[680px] select-none">
          <div
            ref={playheadRef}
            className="pointer-events-none absolute bottom-0 top-0 z-20 w-[2px] bg-amber-400"
            style={{ left: "76px" }}
          />

          <div
            className="space-y-1.5"
            onClick={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const x = e.clientX - rect.left - 76;
              const trackW = Math.max(1, rect.width - 76);
              if (x >= 0) {
                setViewingAnnotation(null);
                seekGlobalTime((x / trackW) * shotOffsets.totalSec);
              }
            }}
          >
            {/* Row 1: SCENES */}
            <div className="flex h-7 items-center gap-2">
              <span className="w-[68px] shrink-0 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
                SCENES
              </span>
              <div className="relative flex h-full flex-1 overflow-hidden rounded bg-zinc-900">
                {project.scenes.map((scene) => {
                  const frames = orderedShots
                    .filter((s) => s.scene_id === scene.id)
                    .reduce((acc, s) => acc + s.duration_frames, 0);
                  const pct = (frames / shotOffsets.totalFrames) * 100;
                  return (
                    <div
                      key={scene.id}
                      style={{ width: `${Math.max(pct, 10)}%`, backgroundColor: scene.color }}
                      className="flex h-full items-center truncate px-2 text-[11px] font-semibold text-zinc-950"
                    >
                      {scene.name}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Selected Transition Adjuster Bar */}
            {selectedTransition && (
              <div
                onClick={(e) => e.stopPropagation()}
                className="flex items-center gap-2 rounded border border-violet-500/50 bg-violet-950/40 px-2.5 py-1 text-[11px] text-violet-100"
              >
                <Blend className="h-3.5 w-3.5 text-violet-300" />
                <span className="font-mono text-[10px]">
                  {selectedTransition.from_shot_id} → {selectedTransition.to_shot_id}
                </span>
                <select
                  value={selectedTransition.kind}
                  onChange={(e) =>
                    void onUpsertTransition(
                      selectedTransition.from_shot_id,
                      selectedTransition.to_shot_id,
                      e.target.value as TransitionKind,
                      selectedTransition.duration_frames,
                    )
                  }
                  className="rounded border border-violet-500/40 bg-zinc-950 px-1.5 py-0.5 text-[10px]"
                >
                  <option value="crossfade">Crossfade</option>
                  <option value="fade_black">Fade to Black</option>
                  <option value="dip_white">Dip to White</option>
                  <option value="wipe_left">Wipe Left</option>
                  <option value="wipe_right">Wipe Right</option>
                </select>
                <label className="flex items-center gap-1 font-mono text-[10px]">
                  <span>{(selectedTransition.duration_frames / project.fps).toFixed(2)}s</span>
                  <input
                    type="range"
                    min={2}
                    max={96}
                    value={selectedTransition.duration_frames}
                    onChange={(e) =>
                      void onUpsertTransition(
                        selectedTransition.from_shot_id,
                        selectedTransition.to_shot_id,
                        selectedTransition.kind,
                        Number(e.target.value),
                      )
                    }
                    className="w-24 accent-violet-400"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => {
                    void onDeleteTransition(selectedTransition.id);
                    setSelectedTransitionId(null);
                  }}
                  className="ml-auto rounded border border-red-800/70 px-1.5 py-0.5 text-[10px] text-red-300 hover:bg-red-950"
                >
                  Remove
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedTransitionId(null)}
                  className="rounded p-0.5 hover:bg-violet-900/50"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}

            {/* Row 2: SHOTS (drag body to reorder, drag edges to trim, drag boundaries for transitions) */}
            <div className="flex h-10 items-center gap-2">
              <span className="w-[68px] shrink-0 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
                SHOTS
              </span>
              <div ref={shotsRowRef} className="relative flex h-full flex-1 gap-0.5">
                {orderedShots.map((shot, idx) => {
                  const preview = shotTrimPreview?.id === shot.id ? shotTrimPreview : null;
                  const tIn = preview ? preview.trim_in_frames : shot.trim_in_frames ?? 0;
                  const tOut = preview ? preview.trim_out_frames : shot.trim_out_frames ?? 0;
                  const effFrames = Math.max(1, shot.duration_frames - tIn - tOut);
                  const pct = (effFrames / shotOffsets.totalFrames) * 100;
                  const active = selectedShot?.id === shot.id;
                  const runPct = runningProgressByShot.get(shot.id);
                  const nextShot = idx < orderedShots.length - 1 ? orderedShots[idx + 1] : null;
                  const existingTr = nextShot
                    ? (project.transitions ?? []).find(
                        (t) => t.from_shot_id === shot.id && t.to_shot_id === nextShot.id,
                      ) ?? null
                    : null;
                  const dragPreviewTr =
                    nextShot &&
                    transitionDrag &&
                    transitionDrag.fromId === shot.id &&
                    transitionDrag.toId === nextShot.id
                      ? transitionDrag.frames
                      : null;

                  return (
                    <div
                      key={shot.id}
                      draggable={!transitionMode}
                      onDragStart={() => setDragShotId(shot.id)}
                      onDragOver={(ev) => {
                        if (dragShotId && dragShotId !== shot.id) ev.preventDefault();
                      }}
                      onDrop={(ev) => {
                        ev.preventDefault();
                        if (!dragShotId || dragShotId === shot.id) return;
                        const ids = orderedShots.map((s) => s.id);
                        const fromIdx = ids.indexOf(dragShotId);
                        const toIdx = ids.indexOf(shot.id);
                        if (fromIdx >= 0 && toIdx >= 0) {
                          ids.splice(fromIdx, 1);
                          ids.splice(toIdx, 0, dragShotId);
                          void onReorderShots(ids);
                        }
                        setDragShotId(null);
                      }}
                      onClick={(ev) => {
                        ev.stopPropagation();
                        setViewingAnnotation(null);
                        setSelectedShotId(shot.id);
                      }}
                      style={{ width: `${pct}%` }}
                      className={`group relative flex h-full cursor-pointer flex-col justify-center overflow-visible rounded border px-2 text-left text-[10px] transition ${
                        active
                          ? "border-amber-400 bg-amber-500/20 text-zinc-100"
                          : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-500"
                      }`}
                    >
                      {/* Left & Right trim handles */}
                      <div
                        onPointerDown={(e) => startShotTrim(e, shot, "in")}
                        className="absolute inset-y-0 left-0 z-10 w-1.5 cursor-ew-resize bg-amber-400/0 hover:bg-amber-400/70"
                        title="Drag to trim shot start"
                      />
                      <div
                        onPointerDown={(e) => startShotTrim(e, shot, "out")}
                        className="absolute inset-y-0 right-0 z-10 w-1.5 cursor-ew-resize bg-amber-400/0 hover:bg-amber-400/70"
                        title="Drag to trim shot end"
                      />

                      <span className="truncate font-semibold">{shot.name}</span>
                      <span className="truncate font-mono text-[9px] text-zinc-400">
                        {(effFrames / project.fps).toFixed(1)}s ·{" "}
                        {shot.backend === "godot" ? "godot · " : ""}
                        {runPct !== undefined ? `${Math.round(runPct * 100)}%` : shot.status}
                      </span>

                      {/* Boundary transition pill / drag handle */}
                      {nextShot && (existingTr || transitionMode || dragPreviewTr !== null) && (
                        <button
                          type="button"
                          onPointerDown={(e) => {
                            if (transitionMode) {
                              startTransitionDrag(e, shot, nextShot, existingTr?.duration_frames ?? 12);
                            }
                          }}
                          onClick={(e) => {
                            e.stopPropagation();
                            if (existingTr) {
                              setSelectedTransitionId(existingTr.id);
                            } else if (transitionMode) {
                              void onUpsertTransition(shot.id, nextShot.id, "crossfade", 12);
                            }
                          }}
                          title={
                            transitionMode
                              ? "Click & drag horizontally to set transition duration"
                              : `Edit ${existingTr?.kind} transition`
                          }
                          className={`absolute -right-3 top-1/2 z-30 -translate-y-1/2 rounded border px-1 py-0.5 font-mono text-[8px] shadow ${
                            transitionMode
                              ? "cursor-ew-resize border-violet-300 bg-violet-600 text-white"
                              : selectedTransitionId === existingTr?.id
                                ? "border-white bg-violet-500 text-white"
                                : "border-violet-400/70 bg-violet-950/95 text-violet-200 hover:bg-violet-800"
                          }`}
                        >
                          {dragPreviewTr !== null
                            ? `${(dragPreviewTr / project.fps).toFixed(1)}s`
                            : existingTr
                              ? `${existingTr.kind === "fade_black" ? "blk" : existingTr.kind === "dip_white" ? "wht" : existingTr.kind === "crossfade" ? "xf" : "wp"} ${(existingTr.duration_frames / project.fps).toFixed(1)}s`
                              : "+"}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Row 3: VIDEO */}
            <div className="flex h-12 items-center gap-2">
              <span className="w-[68px] shrink-0 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
                VIDEO
              </span>
              <div className="flex h-full flex-1 gap-0.5">
                {orderedShots.map((shot) => {
                  const pct = (shot.duration_frames / shotOffsets.totalFrames) * 100;
                  const thumbs =
                    shot.thumbnails?.[activeTier] ??
                    shot.thumbnails?.[shot.active_proxy_tier] ??
                    [];
                  const v = shotCacheBust[shot.id] ?? shot.content_hash ?? "0";
                  return (
                    <div
                      key={shot.id}
                      style={{ width: `${pct}%` }}
                      className="flex h-full overflow-hidden rounded border border-zinc-800 bg-zinc-900"
                    >
                      {thumbs.length > 0 ? (
                        thumbs.map((rel, i) => (
                          <img
                            key={`${shot.id}_${i}`}
                            src={`/api/projects/${project.project_id}/files/${rel}?v=${encodeURIComponent(v)}`}
                            alt=""
                            className="h-full flex-1 object-cover"
                          />
                        ))
                      ) : (
                        <div className="flex h-full w-full items-center justify-center font-mono text-[9px] text-zinc-600">
                          {shot.status}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Row 4: NOTES */}
            <div className="flex h-7 items-center gap-2">
              <span className="w-[68px] shrink-0 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
                NOTES
              </span>
              <div className="relative h-full flex-1 rounded bg-zinc-900/80">
                {annotations
                  .filter((a) => a.target_kind === "shot")
                  .map((ann) => {
                    const pct = Math.max(0, Math.min(100, (ann.global_timecode_sec / shotOffsets.totalSec) * 100));
                    return (
                      <button
                        key={ann.annotation_id}
                        type="button"
                        onClick={(ev) => {
                          ev.stopPropagation();
                          setAnnotating(false);
                          setViewingAnnotation(ann);
                          seekGlobalTime(ann.global_timecode_sec);
                        }}
                        title={ann.instruction_text || ann.annotation_id}
                        style={{ left: `${pct}%` }}
                        className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-white bg-red-500 shadow hover:scale-125"
                      />
                    );
                  })}
                {annotations.filter((a) => a.target_kind === "shot").length === 0 && (
                  <span className="flex h-full items-center px-2 font-mono text-[9px] text-zinc-600">
                    Click &ldquo;Annotate Frame&rdquo; to draw &amp; queue director notes
                  </span>
                )}
              </div>
            </div>

            {/* Row 5: AUDIO */}
            <AudioTrackRow
              tracks={project.audio_tracks}
              analyses={audioAnalyses}
              totalSec={shotOffsets.totalSec}
              playheadSec={displayGlobalSec}
              expanded={Boolean(project.audio_channels_expanded)}
              onToggleExpanded={onToggleAudioChannelsExpanded}
              onUploadAudio={onUploadAudio}
              onGenerateDemoBeat={onGenerateDemoBeat}
              onToggleMute={onToggleAudioMute}
              onUpdateTrack={onUpdateAudioTrack}
              onCutTrack={onCutAudioTrack}
              onDeleteTrack={onDeleteAudioTrack}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
