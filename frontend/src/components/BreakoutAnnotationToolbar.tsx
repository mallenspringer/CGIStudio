import { useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  Circle,
  GripHorizontal,
  Mic,
  MicOff,
  Pencil,
  Pipette,
  Square,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import type { StrokeTool } from "../contracts";
import { STATIC_ANNOTATION_COLORS, type BreakoutPos } from "../hooks/useAnnotationPrefs";

interface BreakoutAnnotationToolbarProps {
  tool: StrokeTool;
  color: string;
  customColor: string | null;
  position: BreakoutPos | null;
  recording?: boolean;
  recordingSec?: number;
  transcribing?: boolean;
  onSelectTool: (tool: StrokeTool) => void;
  onSelectColor: (color: string) => void;
  onPickCustomColor: (hex: string) => void;
  onToggleVoiceRecord?: () => void;
  onUndo: () => void;
  onClear: () => void;
  onMove: (pos: BreakoutPos) => void;
  onClose: () => void;
}

const COLOR_LABELS: Record<string, string> = {
  "#ef4444": "Red",
  "#f59e0b": "Amber",
  "#06b6d4": "Cyan",
};

export default function BreakoutAnnotationToolbar({
  tool,
  color,
  customColor,
  position,
  recording = false,
  recordingSec = 0,
  transcribing = false,
  onSelectTool,
  onSelectColor,
  onPickCustomColor,
  onToggleVoiceRecord,
  onUndo,
  onClear,
  onMove,
  onClose,
}: BreakoutAnnotationToolbarProps) {
  const [colorMenuOpen, setColorMenuOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const colorInputRef = useRef<HTMLInputElement | null>(null);
  const dragStateRef = useRef<{ dx: number; dy: number } | null>(null);

  useEffect(() => {
    const onPointerMove = (e: PointerEvent) => {
      if (!dragStateRef.current || !rootRef.current) return;
      const parent = rootRef.current.offsetParent as HTMLElement | null;
      if (!parent) return;
      const pRect = parent.getBoundingClientRect();
      const tRect = rootRef.current.getBoundingClientRect();
      const nextX = Math.max(
        4,
        Math.min(pRect.width - tRect.width - 4, e.clientX - pRect.left - dragStateRef.current.dx),
      );
      const nextY = Math.max(
        4,
        Math.min(pRect.height - tRect.height - 4, e.clientY - pRect.top - dragStateRef.current.dy),
      );
      onMove({ x: Math.round(nextX), y: Math.round(nextY) });
    };
    const onPointerUp = () => {
      dragStateRef.current = null;
    };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    return () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
    };
  }, [onMove]);

  const startDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!rootRef.current) return;
    const rect = rootRef.current.getBoundingClientRect();
    dragStateRef.current = {
      dx: e.clientX - rect.left,
      dy: e.clientY - rect.top,
    };
    e.preventDefault();
  };

  const handleCustomClick = () => {
    if (!customColor) {
      colorInputRef.current?.click();
    } else {
      onSelectColor(customColor);
      setColorMenuOpen(false);
    }
  };

  const style: React.CSSProperties = position
    ? { left: position.x, top: position.y }
    : { right: 12, top: 12 };

  return (
    <div
      ref={rootRef}
      style={style}
      className="absolute z-40 w-[212px] rounded-lg border border-zinc-600/90 bg-zinc-900/95 text-xs text-zinc-100 shadow-2xl backdrop-blur"
    >
      {/* Draggable header */}
      <div
        onPointerDown={startDrag}
        className="flex cursor-grab items-center justify-between border-b border-zinc-700/80 px-2 py-1 active:cursor-grabbing"
      >
        <div className="flex items-center gap-1 font-mono text-[10px] font-semibold uppercase tracking-wider text-zinc-300">
          <GripHorizontal className="h-3.5 w-3.5 text-zinc-400" />
          Annotate
        </div>
        <button
          type="button"
          onPointerDown={(e) => e.stopPropagation()}
          onClick={onClose}
          className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          title="Close breakout toolbar"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="space-y-2 p-2">
        {/* Record voice note */}
        {onToggleVoiceRecord && (
          <button
            type="button"
            disabled={transcribing}
            onClick={onToggleVoiceRecord}
            className={`flex w-full items-center justify-center gap-1.5 rounded border px-2 py-1.5 font-medium ${
              recording
                ? "animate-pulse border-red-400 bg-red-600 text-white"
                : "border-zinc-700 bg-zinc-800 text-zinc-100 hover:bg-zinc-700"
            } disabled:opacity-50`}
          >
            {recording ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5 text-cyan-300" />}
            {recording
              ? `Stop (${String(Math.floor(recordingSec / 60)).padStart(2, "0")}:${String(recordingSec % 60).padStart(2, "0")})`
              : transcribing
                ? "Transcribing..."
                : "Record Voice"}
          </button>
        )}

        {/* Brush / Circle / Rectangle */}
        <div className="grid grid-cols-3 gap-1">
          {(
            [
              ["pen", "Brush", Pencil],
              ["circle", "Circle", Circle],
              ["box", "Rect", Square],
            ] as [StrokeTool, string, typeof Pencil][]
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => onSelectTool(id)}
              className={`flex flex-col items-center justify-center gap-0.5 rounded border py-1.5 text-[10px] ${
                tool === id
                  ? "border-amber-400 bg-amber-500/20 text-amber-200"
                  : "border-zinc-700 bg-zinc-950/70 text-zinc-300 hover:bg-zinc-800"
              }`}
              title={label}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        {/* Color Dropdown (3 static + 4th custom user color) + Undo/Clear */}
        <div className="relative flex items-center gap-1">
          <button
            type="button"
            onClick={() => setColorMenuOpen((v) => !v)}
            className="flex flex-1 items-center justify-between rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-[11px] hover:bg-zinc-800"
          >
            <span className="flex items-center gap-1.5">
              <span
                className="h-3.5 w-3.5 rounded-full border border-white/60"
                style={{ backgroundColor: color }}
              />
              <span className="truncate">{COLOR_LABELS[color] ?? "Custom"}</span>
            </span>
            <ChevronDown className="h-3 w-3 text-zinc-400" />
          </button>
          <button
            type="button"
            onClick={onUndo}
            className="rounded border border-zinc-700 bg-zinc-950 p-1 text-zinc-300 hover:bg-zinc-800"
            title="Undo stroke"
          >
            <Undo2 className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={onClear}
            className="rounded border border-zinc-700 bg-zinc-950 p-1 text-zinc-300 hover:bg-zinc-800"
            title="Clear strokes"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>

          {colorMenuOpen && (
            <div className="absolute left-0 top-full z-50 mt-1 w-44 rounded border border-zinc-700 bg-zinc-950 p-1 shadow-xl">
              {STATIC_ANNOTATION_COLORS.map((hex) => (
                <button
                  key={hex}
                  type="button"
                  onClick={() => {
                    onSelectColor(hex);
                    setColorMenuOpen(false);
                  }}
                  className={`flex w-full items-center gap-2 rounded px-2 py-1 text-left text-[11px] hover:bg-zinc-800 ${
                    color === hex ? "bg-zinc-800 text-amber-200" : "text-zinc-200"
                  }`}
                >
                  <span
                    className="h-3.5 w-3.5 rounded-full border border-white/50"
                    style={{ backgroundColor: hex }}
                  />
                  {COLOR_LABELS[hex]}
                </button>
              ))}
              <div className="my-1 border-t border-zinc-800" />
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={handleCustomClick}
                  className={`flex flex-1 items-center gap-2 rounded px-2 py-1 text-left text-[11px] hover:bg-zinc-800 ${
                    customColor && color === customColor ? "bg-zinc-800 text-amber-200" : "text-zinc-200"
                  }`}
                >
                  <span
                    className="flex h-3.5 w-3.5 items-center justify-center rounded-full border border-dashed border-zinc-400"
                    style={{ backgroundColor: customColor ?? "transparent" }}
                  />
                  {customColor ? `Custom (${customColor})` : "Custom… (Pick)"}
                </button>
                {customColor && (
                  <button
                    type="button"
                    onClick={() => colorInputRef.current?.click()}
                    className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                    title="Change custom color"
                  >
                    <Pipette className="h-3 w-3" />
                  </button>
                )}
              </div>
            </div>
          )}

          <input
            ref={colorInputRef}
            type="color"
            value={customColor ?? "#22c55e"}
            onChange={(e) => {
              onPickCustomColor(e.target.value);
              setColorMenuOpen(false);
            }}
            className="hidden"
          />
        </div>
      </div>
    </div>
  );
}
