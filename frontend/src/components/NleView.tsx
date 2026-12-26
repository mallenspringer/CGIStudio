import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Download,
  Film,
  Pause,
  Play,
  RefreshCw,
  SkipBack,
  SkipForward,
  StepBack,
  StepForward,
  Volume2,
} from "lucide-react";
import type { AnnotationPacket, JobRecord, ProjectSpec, ShotSummary } from "../contracts";

interface NleViewProps {
  project: ProjectSpec;
  activeTier: string;
  annotations: AnnotationPacket[];
  jobs: JobRecord[];
  shotCacheBust: Record<string, string>;
  onRenderShot: (shotId: string, tier: string) => Promise<void>;
  onRenderAll: (tier: string) => Promise<void>;
  onExportMp4: (tier: string) => Promise<void>;
}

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

export default function NleView({
  project,
  activeTier,
  annotations,
  jobs,
  shotCacheBust,
  onRenderShot,
  onRenderAll,
  onExportMp4,
}: NleViewProps) {
  const orderedShots = useMemo(
    () => [...project.shots].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id)),
    [project.shots],
  );

  const shotOffsets = useMemo(() => {
    let acc = 0;
    const map = new Map<string, { startFrame: number; startSec: number; durationSec: number }>();
    for (const s of orderedShots) {
      const durationSec = s.duration_frames / project.fps;
      map.set(s.id, { startFrame: acc, startSec: acc / project.fps, durationSec });
      acc += s.duration_frames;
    }
    return { map, totalFrames: Math.max(1, acc), totalSec: Math.max(1 / project.fps, acc / project.fps) };
  }, [orderedShots, project.fps]);

  const [selectedShotId, setSelectedShotId] = useState<string>(orderedShots[0]?.id ?? "");
  const [playing, setPlaying] = useState(false);
  const [displayGlobalSec, setDisplayGlobalSec] = useState(0);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const playheadRef = useRef<HTMLDivElement | null>(null);
  const globalSecRef = useRef(0);
  const autoAdvanceRef = useRef(false);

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

  // 60 FPS DOM playhead update (never spams React state)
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
            playheadRef.current.style.left = `${pct}%`;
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
      void video.play();
      setPlaying(true);
    } else {
      video.pause();
      setPlaying(false);
    }
  }, [videoSrc]);

  const stepFrames = useCallback(
    (delta: number) => {
      const video = videoRef.current;
      if (!video) return;
      video.pause();
      setPlaying(false);
      const next = Math.max(0, Math.min(video.duration || 999, video.currentTime + delta / project.fps));
      video.currentTime = next;
    },
    [project.fps],
  );

  const jumpShot = useCallback(
    (dir: -1 | 1) => {
      if (!selectedShot) return;
      const idx = orderedShots.findIndex((s) => s.id === selectedShot.id);
      const nextIdx = Math.max(0, Math.min(orderedShots.length - 1, idx + dir));
      setSelectedShotId(orderedShots[nextIdx].id);
      autoAdvanceRef.current = playing;
    },
    [orderedShots, selectedShot, playing],
  );

  const seekGlobalTime = useCallback(
    (targetGlobalSec: number) => {
      const clamped = Math.max(0, Math.min(shotOffsets.totalSec, targetGlobalSec));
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
    [orderedShots, shotOffsets],
  );

  // Keyboard shortcuts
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
      setPlaying(false);
    }
  };

  const handleVideoLoaded = () => {
    const video = videoRef.current;
    if (!video) return;
    if (autoAdvanceRef.current) {
      autoAdvanceRef.current = false;
      void video.play();
      setPlaying(true);
    }
  };

  const currentShotMeta = selectedShot ? shotOffsets.map.get(selectedShot.id) : null;
  const localFrame = currentShotMeta
    ? Math.max(0, Math.floor((displayGlobalSec - currentShotMeta.startSec) * project.fps + 0.0001))
    : 0;

  return (
    <div className="flex h-full min-h-0 flex-col bg-zinc-950">
      {/* Main Video Stage */}
      <div className="relative flex min-h-0 flex-1 items-center justify-center bg-black p-4">
        {videoSrc ? (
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
          {selectedShot && (
            <button
              type="button"
              onClick={() => void onRenderShot(selectedShot.id, activeTier)}
              className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 hover:bg-zinc-700"
            >
              <RefreshCw className="h-3 w-3 text-amber-400" />
              Render Shot
            </button>
          )}
          <button
            type="button"
            onClick={() => void onRenderAll(activeTier)}
            className="rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 hover:bg-zinc-700"
          >
            Render All ({activeTier})
          </button>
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

      {/* Multi-Row Timeline (Scenes / Shots / Video / Notes / Audio) */}
      <div className="shrink-0 overflow-x-auto bg-zinc-950 p-3">
        <div className="relative min-w-[680px] select-none">
          {/* Playhead line across all 5 tracks */}
          <div
            ref={playheadRef}
            className="pointer-events-none absolute bottom-0 top-0 z-20 w-[2px] bg-amber-400"
            style={{ left: "calc(76px + 0%)" }}
          />

          <div
            className="space-y-1.5"
            onClick={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const x = e.clientX - rect.left - 76;
              const trackW = Math.max(1, rect.width - 76);
              if (x >= 0) {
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

            {/* Row 2: SHOTS */}
            <div className="flex h-10 items-center gap-2">
              <span className="w-[68px] shrink-0 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
                SHOTS
              </span>
              <div className="flex h-full flex-1 gap-0.5">
                {orderedShots.map((shot) => {
                  const pct = (shot.duration_frames / shotOffsets.totalFrames) * 100;
                  const active = selectedShot?.id === shot.id;
                  const runPct = runningProgressByShot.get(shot.id);
                  return (
                    <button
                      key={shot.id}
                      type="button"
                      onClick={(ev) => {
                        ev.stopPropagation();
                        setSelectedShotId(shot.id);
                      }}
                      style={{ width: `${pct}%` }}
                      className={`relative flex h-full flex-col justify-center overflow-hidden rounded border px-2 text-left text-[10px] transition ${
                        active
                          ? "border-amber-400 bg-amber-500/20 text-zinc-100"
                          : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-500"
                      }`}
                    >
                      <span className="truncate font-semibold">{shot.name}</span>
                      <span className="truncate font-mono text-[9px] text-zinc-400">
                        {(shot.duration_frames / project.fps).toFixed(1)}s ·{" "}
                        {runPct !== undefined ? `${Math.round(runPct * 100)}%` : shot.status}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Row 3: VIDEO (Thumbnails) */}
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

            {/* Row 4: ANNOTATIONS */}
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
                          seekGlobalTime(ann.global_timecode_sec);
                        }}
                        title={ann.instruction_text || ann.annotation_id}
                        style={{ left: `${pct}%` }}
                        className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-white bg-red-500 shadow"
                      />
                    );
                  })}
                {annotations.filter((a) => a.target_kind === "shot").length === 0 && (
                  <span className="flex h-full items-center px-2 font-mono text-[9px] text-zinc-600">
                    No shot annotations yet (pause/draw overlay coming in M4)
                  </span>
                )}
              </div>
            </div>

            {/* Row 5: AUDIO */}
            <div className="flex h-8 items-center gap-2">
              <span className="flex w-[68px] shrink-0 items-center gap-1 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
                <Volume2 className="h-3 w-3" /> AUDIO
              </span>
              <div className="flex h-full flex-1 items-center rounded border border-dashed border-zinc-800 bg-zinc-900/50 px-2 font-mono text-[10px] text-zinc-500">
                Waveform &amp; beat-sync track (M6)
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
