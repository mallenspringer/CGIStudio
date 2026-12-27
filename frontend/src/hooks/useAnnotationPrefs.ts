import { useCallback, useEffect, useState } from "react";
import type { StrokeTool } from "../contracts";

export const STATIC_ANNOTATION_COLORS = ["#ef4444", "#f59e0b", "#06b6d4"] as const;

const STORAGE_KEY = "cgistudio.annotationPrefs.v1";

export interface BreakoutPos {
  x: number;
  y: number;
}

export interface AnnotationPrefs {
  tool: StrokeTool;
  color: string;
  customColor: string | null;
  breakoutOpen: boolean;
  breakoutPos: BreakoutPos | null;
}

const DEFAULT_PREFS: AnnotationPrefs = {
  tool: "pen",
  color: STATIC_ANNOTATION_COLORS[0],
  customColor: null,
  breakoutOpen: false,
  breakoutPos: null,
};

function loadPrefs(): AnnotationPrefs {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_PREFS;
    const parsed = JSON.parse(raw) as Partial<AnnotationPrefs>;
    const validTools: StrokeTool[] = ["pen", "arrow", "box", "circle"];
    return {
      tool: parsed.tool && validTools.includes(parsed.tool) ? parsed.tool : "pen",
      color: typeof parsed.color === "string" && parsed.color ? parsed.color : DEFAULT_PREFS.color,
      customColor: typeof parsed.customColor === "string" ? parsed.customColor : null,
      breakoutOpen: Boolean(parsed.breakoutOpen),
      breakoutPos:
        parsed.breakoutPos &&
        typeof parsed.breakoutPos.x === "number" &&
        typeof parsed.breakoutPos.y === "number"
          ? parsed.breakoutPos
          : null,
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

export function useAnnotationPrefs() {
  const [prefs, setPrefs] = useState<AnnotationPrefs>(() => loadPrefs());

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      // Ignore storage quota errors
    }
  }, [prefs]);

  const setTool = useCallback((tool: StrokeTool) => {
    setPrefs((p) => ({ ...p, tool }));
  }, []);

  const setColor = useCallback((color: string) => {
    setPrefs((p) => ({ ...p, color }));
  }, []);

  const setCustomColor = useCallback((hex: string) => {
    setPrefs((p) => ({ ...p, customColor: hex, color: hex }));
  }, []);

  const setBreakoutOpen = useCallback((open: boolean) => {
    setPrefs((p) => ({ ...p, breakoutOpen: open }));
  }, []);

  const setBreakoutPos = useCallback((pos: BreakoutPos | null) => {
    setPrefs((p) => ({ ...p, breakoutPos: pos }));
  }, []);

  return {
    prefs,
    setTool,
    setColor,
    setCustomColor,
    setBreakoutOpen,
    setBreakoutPos,
  };
}
