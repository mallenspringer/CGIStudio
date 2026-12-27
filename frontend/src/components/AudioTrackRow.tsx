import { useEffect, useRef, useState } from "react";
import {
  Layers,
  Music,
  Scissors,
  Sparkles,
  Trash2,
  Upload,
  Volume2,
  VolumeX,
} from "lucide-react";
import type { AudioAnalysis, AudioChannel, AudioTrackRef } from "../contracts";

interface AudioTrackRowProps {
  tracks: AudioTrackRef[];
  analyses: Record<string, AudioAnalysis>;
  totalSec: number;
  playheadSec: number;
  expanded: boolean;
  onToggleExpanded: (expanded: boolean) => Promise<void>;
  onUploadAudio: (file: File, channel?: AudioChannel) => Promise<void>;
  onGenerateDemoBeat: () => Promise<void>;
  onToggleMute: (trackId: string, muted: boolean) => Promise<void>;
  onUpdateTrack: (
    trackId: string,
    patch: Partial<Pick<AudioTrackRef, "offset_sec" | "trim_in_sec" | "trim_out_sec" | "channel" | "muted" | "volume">>,
  ) => Promise<void>;
  onCutTrack: (trackId: string, atSec: number) => Promise<void>;
  onDeleteTrack: (trackId: string) => Promise<void>;
}

const BUILTIN_CHANNELS: { id: AudioChannel; label: string; color: string }[] = [
  { id: "dialog", label: "DIALOG", color: "rgba(56, 189, 248, 0.8)" },
  { id: "narration", label: "NARRATION", color: "rgba(167, 139, 250, 0.8)" },
  { id: "foley", label: "FOLEY", color: "rgba(251, 191, 36, 0.8)" },
  { id: "music", label: "MUSIC", color: "rgba(34, 211, 238, 0.8)" },
];

function ClipWaveformCanvas({
  track,
  analysis,
  barColor,
  showBeats,
}: {
  track: AudioTrackRef;
  analysis: AudioAnalysis | null;
  barColor: string;
  showBeats: boolean;
}) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;
    const draw = () => {
      const rect = wrap.getBoundingClientRect();
      const width = Math.max(1, Math.floor(rect.width));
      const height = Math.max(1, Math.floor(rect.height));
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const midY = height / 2;
      ctx.strokeStyle = "rgba(113, 113, 122, 0.3)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, midY);
      ctx.lineTo(width, midY);
      ctx.stroke();

      if (!analysis || analysis.waveform_peaks.length === 0) return;
      const fullDur = Math.max(0.01, analysis.duration_sec || track.duration_sec || 1);
      const trimIn = Math.max(0, track.trim_in_sec ?? 0);
      const trimOut = Math.max(0, track.trim_out_sec ?? 0);
      const effDur = Math.max(0.05, fullDur - trimIn - trimOut);
      const peaks = analysis.waveform_peaks;

      ctx.fillStyle = track.muted ? "rgba(113, 113, 122, 0.4)" : barColor;
      for (let x = 0; x < width; x += 2) {
        const srcSec = trimIn + (x / width) * effDur;
        const pIdx = Math.min(peaks.length - 1, Math.max(0, Math.floor((srcSec / fullDur) * peaks.length)));
        const amp = peaks[pIdx] ?? 0;
        const halfH = Math.max(1, amp * (height * 0.42));
        ctx.fillRect(x, midY - halfH, 1.5, halfH * 2);
      }

      if (showBeats) {
        const downbeatSet = new Set(analysis.downbeats_sec.map((b) => b.toFixed(3)));
        for (const bSec of analysis.beats_sec) {
          if (bSec < trimIn || bSec > trimIn + effDur) continue;
          const tx = ((bSec - trimIn) / effDur) * width;
          const isDown = downbeatSet.has(bSec.toFixed(3));
          ctx.strokeStyle = isDown ? "rgba(251, 191, 36, 0.95)" : "rgba(245, 158, 11, 0.42)";
          ctx.lineWidth = isDown ? 1.5 : 1;
          ctx.beginPath();
          ctx.moveTo(tx, isDown ? 0 : height * 0.16);
          ctx.lineTo(tx, isDown ? height : height * 0.84);
          ctx.stroke();
        }
      }
    };
    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [track, analysis, barColor, showBeats]);

  return (
    <div ref={wrapRef} className="pointer-events-none absolute inset-0">
      <canvas ref={canvasRef} className="h-full w-full" />
    </div>
  );
}

export default function AudioTrackRow({
  tracks,
  analyses,
  totalSec,
  playheadSec,
  expanded,
  onToggleExpanded,
  onUploadAudio,
  onGenerateDemoBeat,
  onToggleMute,
  onUpdateTrack,
  onCutTrack,
  onDeleteTrack,
}: AudioTrackRowProps) {
  const [showBeats, setShowBeats] = useState(true);
  const [busy, setBusy] = useState(false);
  const [selectedTrackId, setSelectedTrackId] = useState<string | null>(null);
  const [uploadChannel, setUploadChannel] = useState<AudioChannel>("main");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const laneRef = useRef<HTMLDivElement | null>(null);

  const [dragPreview, setDragPreview] = useState<{
    id: string;
    offset_sec: number;
    trim_in_sec: number;
    trim_out_sec: number;
  } | null>(null);

  const safeTotal = Math.max(0.1, totalSec);

  const startClipDrag = (
    e: React.PointerEvent,
    track: AudioTrackRef,
    mode: "move" | "trim-in" | "trim-out",
  ) => {
    e.stopPropagation();
    const lane = laneRef.current;
    if (!lane) return;
    setSelectedTrackId(track.id);
    const laneW = Math.max(1, lane.getBoundingClientRect().width);
    const startX = e.clientX;
    const initOffset = track.offset_sec ?? 0;
    const initTrimIn = track.trim_in_sec ?? 0;
    const initTrimOut = track.trim_out_sec ?? 0;
    const fullDur = Math.max(0.1, track.duration_sec ?? analyses[track.id]?.duration_sec ?? safeTotal);

    const onMove = (ev: PointerEvent) => {
      const dxSec = ((ev.clientX - startX) / laneW) * safeTotal;
      if (mode === "move") {
        setDragPreview({
          id: track.id,
          offset_sec: Math.max(0, Number((initOffset + dxSec).toFixed(3))),
          trim_in_sec: initTrimIn,
          trim_out_sec: initTrimOut,
        });
      } else if (mode === "trim-in") {
        const delta = Math.max(-initTrimIn, Math.min(fullDur - initTrimIn - initTrimOut - 0.1, dxSec));
        setDragPreview({
          id: track.id,
          offset_sec: Math.max(0, Number((initOffset + delta).toFixed(3))),
          trim_in_sec: Math.max(0, Number((initTrimIn + delta).toFixed(3))),
          trim_out_sec: initTrimOut,
        });
      } else {
        const newOut = Math.max(0, Math.min(fullDur - initTrimIn - 0.1, initTrimOut - dxSec));
        setDragPreview({
          id: track.id,
          offset_sec: initOffset,
          trim_in_sec: initTrimIn,
          trim_out_sec: Number(newOut.toFixed(3)),
        });
      }
    };

    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      setDragPreview((cur) => {
        if (cur && cur.id === track.id) {
          void onUpdateTrack(track.id, {
            offset_sec: cur.offset_sec,
            trim_in_sec: cur.trim_in_sec,
            trim_out_sec: cur.trim_out_sec,
          });
        }
        return null;
      });
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    try {
      await onUploadAudio(file, uploadChannel);
    } finally {
      setBusy(false);
    }
  };

  const triggerUpload = (ch: AudioChannel) => {
    setUploadChannel(ch);
    fileInputRef.current?.click();
  };

  const renderClip = (track: AudioTrackRef, barColor: string) => {
    const p = dragPreview?.id === track.id ? dragPreview : null;
    const offset = p ? p.offset_sec : track.offset_sec ?? 0;
    const trimIn = p ? p.trim_in_sec : track.trim_in_sec ?? 0;
    const trimOut = p ? p.trim_out_sec : track.trim_out_sec ?? 0;
    const fullDur = Math.max(0.1, track.duration_sec ?? analyses[track.id]?.duration_sec ?? safeTotal);
    const effDur = Math.max(0.1, fullDur - trimIn - trimOut);
    const leftPct = Math.max(0, Math.min(98, (offset / safeTotal) * 100));
    const widthPct = Math.max(3, Math.min(100 - leftPct, (effDur / safeTotal) * 100));
    const analysis = analyses[track.id] ?? null;
    const selected = selectedTrackId === track.id;

    return (
      <div
        key={track.id}
        onPointerDown={(e) => startClipDrag(e, track, "move")}
        onClick={(ev) => {
          ev.stopPropagation();
          setSelectedTrackId(track.id);
        }}
        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
        className={`group absolute bottom-0.5 top-0.5 cursor-grab overflow-hidden rounded border bg-zinc-950/85 active:cursor-grabbing ${
          selected ? "border-cyan-400" : "border-zinc-700 hover:border-zinc-500"
        }`}
        title="Drag clip to reposition; drag left/right edges to trim"
      >
        <ClipWaveformCanvas
          track={{ ...track, trim_in_sec: trimIn, trim_out_sec: trimOut }}
          analysis={analysis}
          barColor={barColor}
          showBeats={showBeats}
        />
        {/* Left/Right Trim Handles */}
        <div
          onPointerDown={(e) => startClipDrag(e, track, "trim-in")}
          className="absolute inset-y-0 left-0 z-20 w-1.5 cursor-ew-resize bg-cyan-400/0 hover:bg-cyan-400/70"
        />
        <div
          onPointerDown={(e) => startClipDrag(e, track, "trim-out")}
          className="absolute inset-y-0 right-0 z-20 w-1.5 cursor-ew-resize bg-cyan-400/0 hover:bg-cyan-400/70"
        />

        <div className="relative z-10 flex h-full items-center justify-between gap-1 px-2">
          <div className="pointer-events-none flex min-w-0 items-center gap-1 rounded bg-zinc-950/70 px-1 py-0.5 text-[9px]">
            <Music className="h-2.5 w-2.5 shrink-0 text-cyan-400" />
            <span className="truncate font-medium text-zinc-200">{track.name}</span>
            {(analysis?.bpm ?? track.bpm) && (
              <span className="shrink-0 font-mono text-amber-300">
                {(analysis?.bpm ?? track.bpm)!.toFixed(0)}bpm
              </span>
            )}
          </div>
          <div
            className="flex shrink-0 items-center gap-0.5 opacity-90"
            onClick={(ev) => ev.stopPropagation()}
            onPointerDown={(ev) => ev.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => void onCutTrack(track.id, playheadSec)}
              className="rounded bg-zinc-900/90 p-0.5 text-zinc-300 hover:text-amber-300"
              title="Cut audio clip at playhead"
            >
              <Scissors className="h-2.5 w-2.5" />
            </button>
            <button
              type="button"
              onClick={() => void onToggleMute(track.id, !track.muted)}
              className="rounded bg-zinc-900/90 p-0.5 text-zinc-300 hover:text-cyan-300"
              title={track.muted ? "Unmute" : "Mute"}
            >
              {track.muted ? <VolumeX className="h-2.5 w-2.5 text-red-400" /> : <Volume2 className="h-2.5 w-2.5" />}
            </button>
            <button
              type="button"
              onClick={() => void onDeleteTrack(track.id)}
              className="rounded bg-zinc-900/90 p-0.5 text-zinc-400 hover:text-red-400"
              title="Delete audio clip"
            >
              <Trash2 className="h-2.5 w-2.5" />
            </button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-1">
      <input
        ref={fileInputRef}
        type="file"
        accept="audio/*,.wav,.mp3,.ogg,.flac,.m4a"
        onChange={(e) => void handleFileChange(e)}
        className="hidden"
      />

      {!expanded ? (
        <div className="flex h-12 items-center gap-2">
          <div className="flex w-[68px] shrink-0 flex-col gap-0.5">
            <span className="flex items-center gap-1 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
              <Volume2 className="h-3 w-3" /> AUDIO
            </span>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                void onToggleExpanded(true);
              }}
              className="flex items-center gap-0.5 font-mono text-[8px] text-amber-300 hover:text-amber-200"
              title="Expand built-in Dialog, Narration, Foley, Music lanes"
            >
              <Layers className="h-2.5 w-2.5" /> Split
            </button>
          </div>

          <div
            ref={laneRef}
            className="relative flex h-full flex-1 items-center overflow-hidden rounded border border-zinc-800 bg-zinc-900/75"
          >
            {tracks.length > 0 ? (
              tracks.map((t) => renderClip(t, "rgba(34, 211, 238, 0.78)"))
            ) : (
              <div
                className="flex w-full items-center gap-2 px-2 text-[10px]"
                onClick={(ev) => ev.stopPropagation()}
              >
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => triggerUpload("main")}
                  className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2 py-1 font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                >
                  <Upload className="h-3 w-3 text-cyan-400" />
                  Import Audio
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onGenerateDemoBeat()}
                  className="flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-2 py-1 font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
                >
                  <Sparkles className="h-3 w-3 text-amber-300" />
                  Demo Beat (96 BPM)
                </button>
                <span className="truncate font-mono text-[9px] text-zinc-500">
                  Single clean channel · click Split for Dialog/Narration/Foley/Music
                </span>
              </div>
            )}
          </div>
          {tracks.length > 0 && (
            <div className="flex shrink-0 items-center gap-1" onClick={(ev) => ev.stopPropagation()}>
              <button
                type="button"
                onClick={() => setShowBeats((b) => !b)}
                className={`rounded border px-1.5 py-0.5 font-mono text-[9px] ${
                  showBeats
                    ? "border-amber-500/70 bg-amber-500/20 text-amber-200"
                    : "border-zinc-700 bg-zinc-950 text-zinc-400"
                }`}
              >
                Beats
              </button>
              <button
                type="button"
                onClick={() => triggerUpload("main")}
                className="rounded border border-zinc-700 bg-zinc-950 p-1 text-zinc-300 hover:bg-zinc-800"
                title="Import audio clip"
              >
                <Upload className="h-3 w-3" />
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-1">
          <div className="flex items-center justify-between pl-[76px] text-[9px] font-mono text-zinc-400">
            <span>Built-in Audio Channels (drag clips to move, edges to trim)</span>
            <div className="flex items-center gap-1.5" onClick={(ev) => ev.stopPropagation()}>
              <button
                type="button"
                onClick={() => setShowBeats((b) => !b)}
                className={`rounded border px-1.5 py-0.5 ${
                  showBeats ? "border-amber-500/70 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-400"
                }`}
              >
                Beats
              </button>
              <button
                type="button"
                onClick={() => void onToggleExpanded(false)}
                className="rounded border border-zinc-700 px-1.5 py-0.5 text-zinc-300 hover:bg-zinc-800"
              >
                Collapse to 1 Track
              </button>
            </div>
          </div>

          {BUILTIN_CHANNELS.map((ch, idx) => {
            const laneTracks = tracks.filter((t) => {
              const tc = t.channel ?? "main";
              if (tc === ch.id) return true;
              return ch.id === "music" && tc === "main";
            });
            return (
              <div key={ch.id} className="flex h-9 items-center gap-2">
                <button
                  type="button"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    triggerUpload(ch.id);
                  }}
                  className="flex w-[68px] shrink-0 items-center justify-between rounded bg-zinc-900 px-1 py-0.5 font-mono text-[8px] font-semibold tracking-wider text-zinc-300 hover:bg-zinc-800"
                  title={`Import ${ch.label} clip`}
                >
                  <span>{ch.label}</span>
                  <Upload className="h-2.5 w-2.5 text-zinc-500" />
                </button>
                <div
                  ref={idx === 0 ? laneRef : undefined}
                  className="relative flex h-full flex-1 items-center overflow-hidden rounded border border-zinc-800 bg-zinc-900/60"
                >
                  {laneTracks.map((t) => renderClip(t, ch.color))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
