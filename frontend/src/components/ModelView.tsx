import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Bone,
  Circle,
  Grid3x3,
  Hammer,
  PanelTopOpen,
  PenLine,
  Pencil,
  RotateCw,
  Square,
  Sun,
  Trash2,
  Undo2,
  Upload,
  Send,
} from "lucide-react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import BreakoutAnnotationToolbar from "./BreakoutAnnotationToolbar";
import { useAnnotationPrefs } from "../hooks/useAnnotationPrefs";
import type {
  AssetSpec,
  DrawnStroke,
  PluginManifest,
  SelectedPluginRef,
  StrokeTool,
} from "../contracts";

interface ModelViewProps {
  projectId: string;
  assets: AssetSpec[];
  plugins: PluginManifest[];
  assetCacheBust: Record<string, string>;
  onBuildAsset: (assetId: string) => Promise<void>;
  onImportAsset: (file: File) => Promise<void>;
  onNotify: (msg: string) => void;
}

interface ModelStats {
  meshes: number;
  triangles: number;
  bones: number;
  materials: number;
}

type CameraPreset = "reset" | "front" | "side" | "top";

const STROKE_COLORS = ["#ef4444", "#f59e0b", "#06b6d4", "#f8fafc"];

export default function ModelView({
  projectId,
  assets,
  plugins,
  assetCacheBust,
  onBuildAsset,
  onImportAsset,
  onNotify,
}: ModelViewProps) {
  const [selectedAssetId, setSelectedAssetId] = useState<string>(assets[0]?.id ?? "");
  const [wireframe, setWireframe] = useState(false);
  const [showSkeleton, setShowSkeleton] = useState(true);
  const [showGrid, setShowGrid] = useState(true);
  const [turntable, setTurntable] = useState(false);
  const [lightingMode, setLightingMode] = useState<"studio" | "saloon">("studio");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [stats, setStats] = useState<ModelStats>({ meshes: 0, triangles: 0, bones: 0, materials: 0 });

  // Annotation overlay state (persisted preferences, Brush default)
  const { prefs, setTool, setColor, setCustomColor, setBreakoutOpen, setBreakoutPos } =
    useAnnotationPrefs();
  const { tool, color, customColor, breakoutOpen, breakoutPos } = prefs;
  const [annotating, setAnnotating] = useState(false);
  const [strokes, setStrokes] = useState<DrawnStroke[]>([]);
  const [instruction, setInstruction] = useState("");
  const [selectedPluginIds, setSelectedPluginIds] = useState<string[]>([]);
  const [authorPlugin, setAuthorPlugin] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const importFileRef = useRef<HTMLInputElement | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const gridRef = useRef<THREE.GridHelper | null>(null);
  const modelRootRef = useRef<THREE.Group | null>(null);
  const skeletonHelpersRef = useRef<THREE.SkeletonHelper[]>([]);
  const lightGroupRef = useRef<THREE.Group | null>(null);
  const boundsCenterRef = useRef<THREE.Vector3>(new THREE.Vector3(0, 1, 0));
  const boundsSizeRef = useRef<number>(3);
  const turntableRef = useRef(false);
  const activeStrokeRef = useRef<DrawnStroke | null>(null);
  const showSkeletonRef = useRef(showSkeleton);
  const wireframeRef = useRef(wireframe);

  useEffect(() => {
    showSkeletonRef.current = showSkeleton;
  }, [showSkeleton]);

  useEffect(() => {
    wireframeRef.current = wireframe;
  }, [wireframe]);

  const selectedAsset = assets.find((a) => a.id === selectedAssetId) ?? assets[0] ?? null;

  useEffect(() => {
    if (!assets.some((a) => a.id === selectedAssetId) && assets.length > 0) {
      setSelectedAssetId(assets[0].id);
    }
  }, [assets, selectedAssetId]);

  useEffect(() => {
    turntableRef.current = turntable && !annotating;
  }, [turntable, annotating]);

  useEffect(() => {
    const ctrl = controlsRef.current;
    if (!ctrl) return;
    // Keep zoom, pan, and middle-mouse orbit active even while drawing annotations with left-click
    ctrl.enabled = true;
    ctrl.mouseButtons = annotating
      ? {
          LEFT: null as unknown as THREE.MOUSE,
          MIDDLE: THREE.MOUSE.ROTATE,
          RIGHT: THREE.MOUSE.PAN,
        }
      : {
          LEFT: THREE.MOUSE.ROTATE,
          MIDDLE: THREE.MOUSE.DOLLY,
          RIGHT: THREE.MOUSE.PAN,
        };
  }, [annotating]);

  const applyCameraPreset = useCallback((preset: CameraPreset) => {
    const cam = cameraRef.current;
    const ctrl = controlsRef.current;
    if (!cam || !ctrl) return;
    const c = boundsCenterRef.current;
    const dist = Math.max(2.2, boundsSizeRef.current * 1.45);
    if (preset === "front") {
      cam.position.set(c.x, c.y, c.z + dist);
    } else if (preset === "side") {
      cam.position.set(c.x + dist, c.y, c.z);
    } else if (preset === "top") {
      cam.position.set(c.x, c.y + dist * 1.15, c.z + 0.01);
    } else {
      cam.position.set(c.x + dist * 0.72, c.y + dist * 0.42, c.z + dist * 0.85);
    }
    ctrl.target.copy(c);
    ctrl.update();
  }, []);

  const rebuildLights = useCallback((mode: "studio" | "saloon") => {
    const group = lightGroupRef.current;
    if (!group) return;
    while (group.children.length > 0) {
      group.remove(group.children[0]);
    }
    if (mode === "saloon") {
      group.add(new THREE.HemisphereLight(0x8aa8d6, 0x3b2312, 0.55));
      const key = new THREE.DirectionalLight(0xffb36b, 2.2);
      key.position.set(4, 5, 3);
      group.add(key);
      const rim = new THREE.DirectionalLight(0xa8c8ff, 1.8);
      rim.position.set(-4, 4, -5);
      group.add(rim);
    } else {
      group.add(new THREE.HemisphereLight(0xffffff, 0x3f3f46, 0.95));
      const key = new THREE.DirectionalLight(0xfff6eb, 2.0);
      key.position.set(5, 7, 5);
      group.add(key);
      const fill = new THREE.DirectionalLight(0xcbd5e1, 0.9);
      fill.position.set(-5, 3, 2);
      group.add(fill);
      const rim = new THREE.DirectionalLight(0xffffff, 0.7);
      rim.position.set(0, 4, -6);
      group.add(rim);
    }
  }, []);

  // Init Three.js scene once
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x111216);
    sceneRef.current = scene;

    const camera = new THREE.PerspectiveCamera(45, el.clientWidth / Math.max(1, el.clientHeight), 0.05, 200);
    camera.position.set(3, 2, 4);
    cameraRef.current = camera;

    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(el.clientWidth, el.clientHeight);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    el.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.enableRotate = true;
    controls.enablePan = true;
    controls.enableZoom = true;
    controls.screenSpacePanning = true;
    controls.minDistance = 0.2;
    controls.maxDistance = 120;
    controls.rotateSpeed = 0.85;
    controls.zoomSpeed = 1.15;
    controls.panSpeed = 0.9;
    controlsRef.current = controls;

    const grid = new THREE.GridHelper(16, 16, 0x52525b, 0x27272a);
    scene.add(grid);
    gridRef.current = grid;

    const lightGroup = new THREE.Group();
    scene.add(lightGroup);
    lightGroupRef.current = lightGroup;
    rebuildLights("studio");

    const modelRoot = new THREE.Group();
    scene.add(modelRoot);
    modelRootRef.current = modelRoot;

    const resizeObserver = new ResizeObserver(() => {
      if (!el) return;
      const w = el.clientWidth;
      const h = Math.max(1, el.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      if (overlayCanvasRef.current) {
        overlayCanvasRef.current.width = w;
        overlayCanvasRef.current.height = h;
      }
    });
    resizeObserver.observe(el);

    let rafId = 0;
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      if (turntableRef.current && modelRootRef.current) {
        modelRootRef.current.rotation.y += 0.008;
      }
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      controls.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === el) {
        el.removeChild(renderer.domElement);
      }
    };
  }, [rebuildLights]);

  useEffect(() => {
    rebuildLights(lightingMode);
  }, [lightingMode, rebuildLights]);

  useEffect(() => {
    if (gridRef.current) gridRef.current.visible = showGrid;
  }, [showGrid]);

  useEffect(() => {
    for (const helper of skeletonHelpersRef.current) {
      helper.visible = showSkeleton;
    }
  }, [showSkeleton]);

  useEffect(() => {
    const root = modelRootRef.current;
    if (!root) return;
    root.traverse((obj) => {
      if (obj instanceof THREE.Mesh) {
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const m of mats) {
          if (m && "wireframe" in m) {
            (m as THREE.MeshStandardMaterial).wireframe = wireframe;
          }
        }
      }
    });
  }, [wireframe]);

  // Load selected asset GLB
  useEffect(() => {
    const root = modelRootRef.current;
    const scene = sceneRef.current;
    if (!root || !scene || !selectedAsset) return;

    while (root.children.length > 0) root.remove(root.children[0]);
    for (const h of skeletonHelpersRef.current) scene.remove(h);
    skeletonHelpersRef.current = [];
    root.rotation.set(0, 0, 0);

    if (!selectedAsset.glb_path) {
      setLoadError("No GLB built yet. Click 'Build Asset' below.");
      setStats({ meshes: 0, triangles: 0, bones: 0, materials: 0 });
      return;
    }

    const version = assetCacheBust[selectedAsset.id] ?? selectedAsset.content_hash ?? "0";
    const url = `/api/projects/${projectId}/files/${selectedAsset.glb_path}?v=${encodeURIComponent(version)}`;

    setLoading(true);
    setLoadError(null);
    const loader = new GLTFLoader();
    let cancelled = false;

    loader.load(
      url,
      (gltf) => {
        if (cancelled) return;
        const obj = gltf.scene;
        root.add(obj);

        let meshes = 0;
        let triangles = 0;
        let bones = 0;
        const matSet = new Set<THREE.Material>();

        obj.traverse((child) => {
          if (child instanceof THREE.Bone) bones++;
          if (child instanceof THREE.Mesh) {
            meshes++;
            const geo = child.geometry;
            triangles += geo.index ? geo.index.count / 3 : (geo.attributes.position?.count ?? 0) / 3;
            const mats = Array.isArray(child.material) ? child.material : [child.material];
            for (const m of mats) {
              matSet.add(m);
              if (m && "wireframe" in m) {
                (m as THREE.MeshStandardMaterial).wireframe = wireframeRef.current;
              }
            }
          }
          if (child instanceof THREE.SkinnedMesh) {
            const helper = new THREE.SkeletonHelper(child.skeleton.bones[0] ?? obj);
            helper.visible = showSkeletonRef.current;
            scene.add(helper);
            skeletonHelpersRef.current.push(helper);
          }
        });

        // Compute bounding box & auto-frame
        const box = new THREE.Box3().setFromObject(obj);
        if (!box.isEmpty()) {
          const center = box.getCenter(new THREE.Vector3());
          const size = box.getSize(new THREE.Vector3());
          boundsCenterRef.current.copy(center);
          boundsSizeRef.current = Math.max(size.x, size.y, size.z, 1.5);
          applyCameraPreset("reset");
        }

        setStats({
          meshes,
          triangles: Math.round(triangles),
          bones,
          materials: matSet.size,
        });
        setLoading(false);
      },
      undefined,
      () => {
        if (cancelled) return;
        setLoading(false);
        setLoadError("GLB not found yet on disk. Click 'Build Asset' to generate it with Blender 5.2.");
        setStats({ meshes: 0, triangles: 0, bones: 0, materials: 0 });
      },
    );

    return () => {
      cancelled = true;
    };
  }, [projectId, selectedAsset, assetCacheBust, applyCameraPreset]);

  // Redraw annotation strokes on overlay canvas
  const redrawOverlay = useCallback(
    (list: DrawnStroke[], active: DrawnStroke | null = null) => {
      const canvas = overlayCanvasRef.current;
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
          const [x0, y0] = [s.points[0][0] * w, s.points[0][1] * h];
          const last = s.points[s.points.length - 1];
          const [x1, y1] = [last[0] * w, last[1] * h];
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
          const [x0, y0] = [s.points[0][0] * w, s.points[0][1] * h];
          const last = s.points[s.points.length - 1];
          ctx.strokeRect(x0, y0, last[0] * w - x0, last[1] * h - y0);
        } else if (s.tool === "circle") {
          const [x0, y0] = [s.points[0][0] * w, s.points[0][1] * h];
          const last = s.points[s.points.length - 1];
          const cx = (x0 + last[0] * w) / 2;
          const cy = (y0 + last[1] * h) / 2;
          ctx.beginPath();
          ctx.ellipse(cx, cy, Math.abs(last[0] * w - x0) / 2, Math.abs(last[1] * h - y0) / 2, 0, 0, Math.PI * 2);
          ctx.stroke();
        }
      }
    },
    [],
  );

  useEffect(() => {
    redrawOverlay(strokes, null);
  }, [strokes, annotating, redrawOverlay]);

  const toNormPoint = (e: React.PointerEvent<HTMLCanvasElement>): [number, number] => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
    return [x, y];
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!annotating) return;
    if (e.button !== 0) {
      // Forward middle/right button drags to Three.js canvas for orbit/pan while annotating
      const dom = rendererRef.current?.domElement;
      if (dom) {
        dom.dispatchEvent(new PointerEvent("pointerdown", e.nativeEvent));
      }
      return;
    }
    e.currentTarget.setPointerCapture(e.pointerId);
    const p = toNormPoint(e);
    activeStrokeRef.current = { tool, color, width: 3.5, points: [p] };
    redrawOverlay(strokes, activeStrokeRef.current);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!annotating) return;
    if (!activeStrokeRef.current) {
      const dom = rendererRef.current?.domElement;
      if (dom && e.buttons !== 0) {
        dom.dispatchEvent(new PointerEvent("pointermove", e.nativeEvent));
      }
      return;
    }
    const p = toNormPoint(e);
    const cur = activeStrokeRef.current;
    if (cur.tool === "pen") {
      cur.points.push(p);
    } else {
      cur.points = [cur.points[0], p];
    }
    redrawOverlay(strokes, cur);
  };

  const handleOverlayWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    if (!annotating) return;
    const dom = rendererRef.current?.domElement;
    if (dom) {
      dom.dispatchEvent(new WheelEvent("wheel", e.nativeEvent));
    }
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!activeStrokeRef.current) {
      if (annotating) {
        const dom = rendererRef.current?.domElement;
        if (dom) {
          dom.dispatchEvent(new PointerEvent("pointerup", e.nativeEvent));
        }
      }
      return;
    }
    const finished = activeStrokeRef.current;
    activeStrokeRef.current = null;
    setStrokes((prev) => [...prev, finished]);
  };

  const handleSubmitAnnotation = async () => {
    if (!selectedAsset || !rendererRef.current || !sceneRef.current || !cameraRef.current) return;
    setSubmitting(true);
    try {
      rendererRef.current.render(sceneRef.current, cameraRef.current);
      const dataUrl = rendererRef.current.domElement.toDataURL("image/png");
      const selectedPlugins: SelectedPluginRef[] = selectedPluginIds.map((id) => ({ plugin_id: id }));

      const res = await fetch(`/api/projects/${projectId}/annotations/asset-snapshot`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          asset_id: selectedAsset.id,
          instruction_text: instruction.trim(),
          snapshot_data_url: dataUrl,
          drawn_strokes_json: strokes,
          selected_plugins: selectedPlugins,
          author_plugin_request: authorPlugin,
        }),
      });
      if (!res.ok) {
        throw new Error(await res.text());
      }
      setStrokes([]);
      setInstruction("");
      setAnnotating(false);
      onNotify(`Queued asset annotation for ${selectedAsset.name}.`);
    } catch (err) {
      onNotify(`Annotation failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex h-full flex-col bg-zinc-950">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 bg-zinc-900/90 px-3 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-1">
          {(["reset", "front", "side", "top"] as CameraPreset[]).map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => applyCameraPreset(p)}
              className="rounded border border-zinc-700 bg-zinc-800 px-2 py-1 capitalize text-zinc-200 hover:bg-zinc-700"
            >
              {p === "reset" ? "3/4" : p}
            </button>
          ))}
          <span className="mx-1 text-zinc-700">|</span>
          <button
            type="button"
            onClick={() => setWireframe((v) => !v)}
            className={`rounded border px-2 py-1 ${wireframe ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 bg-zinc-800 text-zinc-300"}`}
          >
            Wire
          </button>
          <button
            type="button"
            onClick={() => setShowSkeleton((v) => !v)}
            className={`flex items-center gap-1 rounded border px-2 py-1 ${showSkeleton ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 bg-zinc-800 text-zinc-300"}`}
          >
            <Bone className="h-3 w-3" /> Bones
          </button>
          <button
            type="button"
            onClick={() => setShowGrid((v) => !v)}
            className={`flex items-center gap-1 rounded border px-2 py-1 ${showGrid ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 bg-zinc-800 text-zinc-300"}`}
          >
            <Grid3x3 className="h-3 w-3" /> Grid
          </button>
          <button
            type="button"
            onClick={() => setTurntable((v) => !v)}
            className={`flex items-center gap-1 rounded border px-2 py-1 ${turntable ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 bg-zinc-800 text-zinc-300"}`}
          >
            <RotateCw className="h-3 w-3" /> Spin
          </button>
          <button
            type="button"
            onClick={() => setLightingMode((m) => (m === "studio" ? "saloon" : "studio"))}
            className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2 py-1 capitalize text-zinc-200 hover:bg-zinc-700"
          >
            <Sun className="h-3 w-3 text-amber-400" /> {lightingMode}
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          <input
            ref={importFileRef}
            type="file"
            accept=".blend,.glb,.gltf,.obj,.fbx"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) void onImportAsset(f);
            }}
            className="hidden"
          />
          <button
            type="button"
            onClick={() => importFileRef.current?.click()}
            className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 font-medium text-zinc-100 hover:bg-zinc-700"
            title="Import human-created .blend, .glb, .obj, or .fbx model"
          >
            <Upload className="h-3.5 w-3.5 text-cyan-400" />
            Import Model
          </button>
          <button
            type="button"
            onClick={() => setBreakoutOpen(!breakoutOpen)}
            className={`flex items-center gap-1 rounded border px-2 py-1 font-medium ${
              breakoutOpen
                ? "border-amber-400 bg-amber-500/20 text-amber-200"
                : "border-zinc-700 bg-zinc-800 text-zinc-200 hover:bg-zinc-700"
            }`}
            title="Toggle floating draggable annotation toolbar"
          >
            <PanelTopOpen className="h-3.5 w-3.5" />
            Bar
          </button>
          <button
            type="button"
            onClick={() => setAnnotating((v) => !v)}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 font-medium ${
              annotating ? "bg-red-500 text-white" : "bg-amber-500 text-zinc-950 hover:bg-amber-400"
            }`}
          >
            <PenLine className="h-3.5 w-3.5" />
            {annotating ? "Exit Annotate" : "Annotate 3D"}
          </button>
        </div>
      </div>

      {/* Viewport */}
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <div ref={containerRef} className="h-full w-full" />

        {/* Draw Overlay Canvas */}
        <canvas
          ref={overlayCanvasRef}
          className={`absolute inset-0 h-full w-full ${annotating ? "cursor-crosshair pointer-events-auto" : "pointer-events-none"}`}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onWheel={handleOverlayWheel}
          onContextMenu={(e) => {
            if (annotating) e.preventDefault();
          }}
        />

        {/* Stats Badge */}
        <div className="pointer-events-none absolute left-3 top-3 flex gap-3 rounded bg-zinc-950/80 px-2.5 py-1 font-mono text-[10px] text-zinc-300 backdrop-blur">
          <span>Meshes: {stats.meshes}</span>
          <span>Tris: {stats.triangles.toLocaleString()}</span>
          <span>Bones: {stats.bones}</span>
          <span>Mats: {stats.materials}</span>
        </div>

        {/* Navigation Controls Hint */}
        <div className="pointer-events-none absolute bottom-3 left-3 rounded bg-zinc-950/75 px-2 py-1 font-mono text-[10px] text-zinc-400 backdrop-blur">
          {annotating
            ? "LMB Draw · MMB Orbit · RMB Pan · Scroll Zoom"
            : "LMB Orbit · RMB Pan · Scroll Zoom"}
        </div>

        {loading && (
          <div className="absolute inset-0 flex items-center justify-center bg-zinc-950/60 text-xs text-zinc-200">
            Loading GLB...
          </div>
        )}
        {loadError && !loading && (
          <div className="absolute inset-x-0 top-12 mx-auto w-fit rounded border border-amber-700/60 bg-amber-950/90 px-4 py-2 text-xs text-amber-100">
            {loadError}
          </div>
        )}

        {/* Floating draggable breakout toolbar */}
        {breakoutOpen && (
          <BreakoutAnnotationToolbar
            tool={tool}
            color={color}
            customColor={customColor}
            position={breakoutPos}
            onSelectTool={(t) => {
              setTool(t);
              setAnnotating(true);
            }}
            onSelectColor={setColor}
            onPickCustomColor={setCustomColor}
            onUndo={() => setStrokes((s) => s.slice(0, -1))}
            onClear={() => setStrokes([])}
            onMove={setBreakoutPos}
            onClose={() => setBreakoutOpen(false)}
          />
        )}

        {/* Annotation Composer Drawer */}
        {annotating && (
          <div className="absolute inset-x-3 bottom-3 rounded-lg border border-zinc-700 bg-zinc-900/95 p-3 shadow-xl backdrop-blur">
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
                  className={`flex items-center gap-1 rounded border px-2 py-1 capitalize ${tool === id ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-300"}`}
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
                    className={`h-4 w-4 rounded-full border ${color === c ? "border-white scale-110" : "border-zinc-700"}`}
                    style={{ backgroundColor: c }}
                  />
                ))}
              </div>
              <button
                type="button"
                onClick={() => setBreakoutOpen(!breakoutOpen)}
                className={`ml-auto flex items-center gap-1 rounded border px-2 py-1 text-[11px] ${
                  breakoutOpen ? "border-amber-400 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-300 hover:bg-zinc-800"
                }`}
                title="Open floating breakout toolbar"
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
              <input
                type="text"
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
                placeholder="Describe model/rig adjustment for the agent..."
                className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100"
              />
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleSubmitAnnotation()}
                className="flex items-center gap-1.5 rounded bg-amber-500 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                Queue Note
              </button>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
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
                    className={`rounded border px-2 py-0.5 ${active ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-400"}`}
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

      {/* Bottom Asset Selector */}
      <div className="flex shrink-0 items-center justify-between border-t border-zinc-800 bg-zinc-900 px-3 py-2 text-xs">
        <div className="flex items-center gap-2">
          {assets.map((asset) => (
            <button
              key={asset.id}
              type="button"
              onClick={() => setSelectedAssetId(asset.id)}
              className={`rounded border px-3 py-1.5 text-left ${
                selectedAsset?.id === asset.id
                  ? "border-amber-500 bg-amber-500/15 text-zinc-100"
                  : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:border-zinc-700"
              }`}
            >
              <span className="font-medium">{asset.name}</span>
              <span className="ml-2 font-mono text-[10px] text-zinc-500">
                {asset.rigged ? "rigged" : asset.kind}
              </span>
            </button>
          ))}
        </div>

        {selectedAsset && (
          <button
            type="button"
            onClick={() => void onBuildAsset(selectedAsset.id)}
            className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700"
          >
            <Hammer className="h-3.5 w-3.5 text-amber-400" />
            Build / Rebuild Asset
          </button>
        )}
      </div>
    </div>
  );
}
