import { useEffect, useRef, useState } from "react";
import { Music, Sparkles, Trash2, Upload, Volume2, VolumeX } from "lucide-react";
import type { AudioAnalysis, AudioTrackRef } from "../contracts";

interface AudioTrackRowProps {
  tracks: AudioTrackRef[];
  analyses: Record<string, AudioAnalysis>;
  totalSec: number;
  onUploadAudio: (file: File) => Promise<void>;
  onGenerateDemoBeat: () => Promise<void>;
  onToggleMute: (trackId: string, muted: boolean) => Promise<void>;
  onDeleteTrack: (trackId: string) => Promise<void>;
}

export default function AudioTrackRow({
  tracks,
  analyses,
  totalSec,
  onUploadAudio,
  onGenerateDemoBeat,
  onToggleMute,
  onDeleteTrack,
}: AudioTrackRowProps) {
  const [showBeats, setShowBeats] = useState(true);
  const [busy, setBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const canvasWrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const activeTrack = tracks[0] ?? null;
  const activeAnalysis = activeTrack ? analyses[activeTrack.id] ?? null : null;

  useEffect(() => {
    const wrap = canvasWrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas || !activeTrack) return;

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

      const safeTotal = Math.max(0.01, totalSec);
      const midY = height / 2;
      const offset = activeTrack.offset_sec ?? 0;

      // Subtle center line
      ctx.strokeStyle = "rgba(113, 113, 122, 0.35)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, midY);
      ctx.lineTo(width, midY);
      ctx.stroke();

      if (activeAnalysis && activeAnalysis.waveform_peaks.length > 0) {
        const peaks = activeAnalysis.waveform_peaks;
        const trackDur = Math.max(0.01, activeAnalysis.duration_sec || safeTotal);
        const barColor = activeTrack.muted ? "rgba(113, 113, 122, 0.45)" : "rgba(34, 211, 238, 0.78)";
        ctx.fillStyle = barColor;

        const barStep = 2;
        for (let x = 0; x < width; x += barStep) {
          const tSec = (x / width) * safeTotal - offset;
          if (tSec < 0 || tSec > trackDur) continue;
          const pIdx = Math.min(peaks.length - 1, Math.max(0, Math.floor((tSec / trackDur) * peaks.length)));
          const amp = peaks[pIdx] ?? 0;
          const halfH = Math.max(1, amp * (height * 0.44));
          ctx.fillRect(x, midY - halfH, 1.5, halfH * 2);
        }

        if (showBeats) {
          const downbeatSet = new Set(activeAnalysis.downbeats_sec.map((b) => b.toFixed(3)));
          for (const bSec of activeAnalysis.beats_sec) {
            const tx = ((bSec + offset) / safeTotal) * width;
            if (tx < 0 || tx > width) continue;
            const isDown = downbeatSet.has(bSec.toFixed(3));
            ctx.strokeStyle = isDown
              ? "rgba(251, 191, 36, 0.95)"
              : "rgba(245, 158, 11, 0.42)";
            ctx.lineWidth = isDown ? 1.5 : 1;
            ctx.beginPath();
            ctx.moveTo(tx, isDown ? 0 : height * 0.14);
            ctx.lineTo(tx, isDown ? height : height * 0.86);
            ctx.stroke();
          }
        }
      }
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [activeTrack, activeAnalysis, totalSec, showBeats]);

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    try {
      await onUploadAudio(file);
    } finally {
      setBusy(false);
    }
  };

  const handleDemoClick = async (ev: React.MouseEvent) => {
    ev.stopPropagation();
    setBusy(true);
    try {
      await onGenerateDemoBeat();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-12 items-center gap-2">
      <input
        ref={fileInputRef}
        type="file"
        accept="audio/*,.wav,.mp3,.ogg,.flac,.m4a"
        onChange={(e) => void handleFileChange(e)}
        className="hidden"
      />
      <span className="flex w-[68px] shrink-0 items-center gap-1 font-mono text-[10px] font-semibold tracking-wider text-zinc-400">
        <Volume2 className="h-3 w-3" /> AUDIO
      </span>

      <div
        ref={canvasWrapRef}
        className="relative flex h-full flex-1 items-center overflow-hidden rounded border border-zinc-800 bg-zinc-900/75"
      >
        {activeTrack ? (
          <>
            <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" />
            <div className="relative z-10 flex w-full items-center justify-between gap-2 px-2">
              <div className="pointer-events-none flex min-w-0 items-center gap-1.5 rounded bg-zinc-950/75 px-1.5 py-0.5 text-[10px]">
                <Music className="h-3 w-3 shrink-0 text-cyan-400" />
                <span className="truncate font-medium text-zinc-200">{activeTrack.name}</span>
                <span className="shrink-0 font-mono text-[9px] text-amber-300">
                  {activeAnalysis ? `${activeAnalysis.bpm.toFixed(1)} BPM` : activeTrack.bpm ? `${activeTrack.bpm.toFixed(1)} BPM` : "Analyzing..."}
                </span>
              </div>

              <div className="flex shrink-0 items-center gap-1" onClick={(ev) => ev.stopPropagation()}>
                <button
                  type="button"
                  onClick={() => setShowBeats((b) => !b)}
                  className={`rounded border px-1.5 py-0.5 font-mono text-[9px] ${
                    showBeats
                      ? "border-amber-500/70 bg-amber-500/20 text-amber-200"
                      : "border-zinc-700 bg-zinc-950/80 text-zinc-400"
                  }`}
                  title="Toggle beat/downbeat ticks"
                >
                  Beats
                </button>
                <button
                  type="button"
                  onClick={() => void onToggleMute(activeTrack.id, !activeTrack.muted)}
                  className="rounded border border-zinc-700 bg-zinc-950/80 p-1 text-zinc-300 hover:bg-zinc-800"
                  title={activeTrack.muted ? "Unmute track" : "Mute track"}
                >
                  {activeTrack.muted ? <VolumeX className="h-3 w-3 text-red-400" /> : <Volume2 className="h-3 w-3 text-cyan-300" />}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => fileInputRef.current?.click()}
                  className="rounded border border-zinc-700 bg-zinc-950/80 p-1 text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
                  title="Import another audio track"
                >
                  <Upload className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  onClick={() => void onDeleteTrack(activeTrack.id)}
                  className="rounded border border-zinc-700 bg-zinc-950/80 p-1 text-zinc-400 hover:bg-red-950 hover:text-red-300"
                  title="Remove audio track"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            </div>
          </>
        ) : (
          <div className="flex w-full items-center gap-2 px-2 text-[10px]" onClick={(ev) => ev.stopPropagation()}>
            <button
              type="button"
              disabled={busy}
              onClick={() => fileInputRef.current?.click()}
              className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2 py-1 font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
            >
              <Upload className="h-3 w-3 text-cyan-400" />
              Import WAV/MP3
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={(ev) => void handleDemoClick(ev)}
              className="flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-2 py-1 font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3 text-amber-300" />
              Demo Beat (96 BPM)
            </button>
            <span className="truncate font-mono text-[9px] text-zinc-500">
              Waveform &amp; beat-sync ticks appear here after analysis
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
