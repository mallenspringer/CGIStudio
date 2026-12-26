import { useEffect, useState } from "react";
import {
  Box,
  Clapperboard,
  Download,
  Film,
  ListChecks,
  Plug,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import ModelView from "./components/ModelView";
import NleView from "./components/NleView";
import type {
  AnnotationPacket,
  ExportItem,
  JobRecord,
  PluginDiscoveryResponse,
  ProjectSpec,
  RenderTierConfig,
  WsJobEvent,
} from "./contracts";

type ViewMode = "model" | "nle";

export default function App() {
  const [viewMode, setViewMode] = useState<ViewMode>("nle");
  const [activeTier, setActiveTier] = useState<string>("blocking");
  const [tiers, setTiers] = useState<Record<string, RenderTierConfig>>({});
  const [plugins, setPlugins] = useState<PluginDiscoveryResponse>({ plugins: [], errors: [] });
  const [projects, setProjects] = useState<ProjectSpec[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [annotations, setAnnotations] = useState<AnnotationPacket[]>([]);
  const [exportsList, setExportsList] = useState<ExportItem[]>([]);
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [assetCacheBust, setAssetCacheBust] = useState<Record<string, string>>({});
  const [shotCacheBust, setShotCacheBust] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const activeProject = projects.find((p) => p.project_id === activeProjectId) ?? null;

  const loadStatus = async () => {
    setError(null);
    try {
      const [tRes, pRes, prRes] = await Promise.all([
        fetch("/api/config/tiers"),
        fetch("/api/plugins"),
        fetch("/api/projects"),
      ]);
      if (!tRes.ok || !pRes.ok || !prRes.ok) {
        throw new Error(`Daemon returned HTTP ${tRes.status}/${pRes.status}/${prRes.status}`);
      }
      setTiers((await tRes.json()) as Record<string, RenderTierConfig>);
      setPlugins((await pRes.json()) as PluginDiscoveryResponse);
      const projectList = (await prRes.json()) as ProjectSpec[];
      setProjects(projectList);
      setActiveProjectId((prev) => prev ?? projectList[0]?.project_id ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backend daemon unreachable.");
    }
  };

  const loadProjectExtras = async (projectId: string) => {
    try {
      const [aRes, eRes] = await Promise.all([
        fetch(`/api/projects/${projectId}/annotations`),
        fetch(`/api/projects/${projectId}/exports`),
      ]);
      if (aRes.ok) setAnnotations((await aRes.json()) as AnnotationPacket[]);
      if (eRes.ok) setExportsList((await eRes.json()) as ExportItem[]);
    } catch {
      // Non-fatal
    }
  };

  useEffect(() => {
    void loadStatus();
  }, []);

  useEffect(() => {
    if (!activeProjectId) {
      setJobs([]);
      setAnnotations([]);
      setExportsList([]);
      setWsConnected(false);
      return;
    }

    void loadProjectExtras(activeProjectId);

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${protocol}//${window.location.host}/ws/projects/${activeProjectId}`);

    ws.onopen = () => setWsConnected(true);
    ws.onclose = () => setWsConnected(false);
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data) as WsJobEvent;
      if (msg.type === "snapshot") {
        setJobs(msg.jobs);
      } else if (msg.type === "job_enqueued" || msg.type === "job_started" || msg.type === "job_finished") {
        setJobs((prev) => {
          const idx = prev.findIndex((j) => j.id === msg.job.id);
          if (idx === -1) return [...prev, msg.job];
          const copy = [...prev];
          copy[idx] = msg.job;
          return copy;
        });
      } else if (msg.type === "job_progress") {
        setJobs((prev) =>
          prev.map((j) => (j.id === msg.job_id ? { ...j, progress: msg.progress } : j)),
        );
      } else if (msg.type === "asset_updated") {
        setAssetCacheBust((prev) => ({
          ...prev,
          [msg.asset_id]: msg.content_hash ?? String(Date.now()),
        }));
        setNotice(`Asset '${msg.asset_id}' rebuilt.`);
      } else if (msg.type === "shot_updated") {
        setProjects((prev) =>
          prev.map((p) => {
            if (p.project_id !== msg.project_id) return p;
            return {
              ...p,
              shots: p.shots.map((s) => (s.id === msg.shot.id ? msg.shot : s)),
            };
          }),
        );
        if (msg.shot.status === "ready") {
          setShotCacheBust((prev) => ({
            ...prev,
            [msg.shot.id]: msg.shot.content_hash ?? String(Date.now()),
          }));
        }
      } else if (msg.type === "export_ready") {
        setNotice(`MP4 Export ready: ${msg.export_path}`);
        void loadProjectExtras(msg.project_id);
      }
    };

    return () => {
      ws.close();
    };
  }, [activeProjectId]);

  const handleSeedCrowSaloon = async () => {
    setError(null);
    const res = await fetch("/api/projects/seed/crow-in-the-saloon", { method: "POST" });
    if (!res.ok) {
      setError(`Seed failed: ${await res.text()}`);
      return;
    }
    const seeded = (await res.json()) as ProjectSpec;
    setProjects((prev) => {
      const rest = prev.filter((p) => p.project_id !== seeded.project_id);
      return [...rest, seeded].sort((a, b) => a.project_id.localeCompare(b.project_id));
    });
    setActiveProjectId(seeded.project_id);
    setNotice("Loaded 'Crow in the Saloon' (2 assets, 5 shots).");
  };

  const handleBuildAsset = async (assetId: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/assets/${assetId}/build`, {
      method: "POST",
    });
    if (!res.ok) {
      setError(`Build asset failed: ${await res.text()}`);
      return;
    }
    setNotice(`Queued Blender 5.2 build for '${assetId}'.`);
  };

  const handleRenderShot = async (shotId: string, tier: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/${shotId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tier }),
    });
    if (!res.ok) {
      setError(`Render shot failed: ${await res.text()}`);
      return;
    }
    setNotice(`Queued ${tier} render for ${shotId}.`);
  };

  const handleRenderAll = async (tier: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/render-all`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tier }),
    });
    if (!res.ok) {
      setError(`Render all failed: ${await res.text()}`);
      return;
    }
    setNotice(`Queued full ${tier} batch render.`);
  };

  const handleExportMp4 = async (tier: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tier }),
    });
    if (!res.ok) {
      setError(`Export failed: ${await res.text()}`);
      return;
    }
    setNotice(`Queued MP4 export (${tier}).`);
  };

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-100">
      {/* Top Bar */}
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-zinc-800 bg-zinc-900 px-4">
        <div className="flex items-center gap-2.5">
          <Film className="h-5 w-5 text-amber-400" />
          <span className="font-semibold tracking-tight">CGIStudio</span>
          {projects.length > 0 && (
            <select
              value={activeProjectId ?? ""}
              onChange={(e) => setActiveProjectId(e.target.value)}
              className="rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-100"
            >
              {projects.map((p) => (
                <option key={p.project_id} value={p.project_id}>
                  {p.title}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => void handleSeedCrowSaloon()}
            className="flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-xs font-medium text-amber-200 hover:bg-amber-500/20"
          >
            <Sparkles className="h-3 w-3" />
            Seed Crow Saloon
          </button>
        </div>

        <div className="flex items-center gap-1 rounded-md bg-zinc-950 p-1">
          <button
            type="button"
            onClick={() => setViewMode("model")}
            className={`flex items-center gap-1.5 rounded px-3 py-1 text-xs font-medium transition ${
              viewMode === "model" ? "bg-amber-500 text-zinc-950" : "text-zinc-400 hover:text-zinc-100"
            }`}
          >
            <Box className="h-3.5 w-3.5" />
            Model View
          </button>
          <button
            type="button"
            onClick={() => setViewMode("nle")}
            className={`flex items-center gap-1.5 rounded px-3 py-1 text-xs font-medium transition ${
              viewMode === "nle" ? "bg-amber-500 text-zinc-950" : "text-zinc-400 hover:text-zinc-100"
            }`}
          >
            <Clapperboard className="h-3.5 w-3.5" />
            NLE View
          </button>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Render Tier"
            value={activeTier}
            onChange={(e) => setActiveTier(e.target.value)}
            className="rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-100"
          >
            {Object.keys(tiers).length > 0 ? (
              Object.keys(tiers).map((key) => (
                <option key={key} value={key}>
                  {key}
                </option>
              ))
            ) : (
              <option value="blocking">blocking</option>
            )}
          </select>
          <button
            type="button"
            onClick={() => void loadStatus()}
            className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 text-xs hover:bg-zinc-700"
          >
            <RefreshCw className="h-3 w-3" />
            Refresh
          </button>
        </div>
      </header>

      {(error || notice) && (
        <div
          className={`shrink-0 border-b px-4 py-1.5 text-xs ${
            error
              ? "border-red-900/70 bg-red-950/60 text-red-200"
              : "border-emerald-900/70 bg-emerald-950/50 text-emerald-200"
          }`}
        >
          {error ?? notice}
        </div>
      )}

      {activeProject ? (
        <div className="flex min-h-0 flex-1">
          <div className="min-w-0 flex-1">
            {viewMode === "model" ? (
              <ModelView
                projectId={activeProject.project_id}
                assets={activeProject.assets}
                plugins={plugins.plugins}
                assetCacheBust={assetCacheBust}
                onBuildAsset={handleBuildAsset}
                onNotify={(m) => {
                  setError(null);
                  setNotice(m);
                }}
              />
            ) : (
              <NleView
                project={activeProject}
                activeTier={activeTier}
                annotations={annotations}
                jobs={jobs}
                shotCacheBust={shotCacheBust}
                onRenderShot={handleRenderShot}
                onRenderAll={handleRenderAll}
                onExportMp4={handleExportMp4}
              />
            )}
          </div>

          {/* Persistent Right Dock */}
          <aside className="flex w-72 shrink-0 flex-col gap-4 overflow-auto border-l border-zinc-800 bg-zinc-900/60 p-3">
            <div>
              <div className="mb-1.5 flex items-center justify-between text-xs font-semibold">
                <span className="flex items-center gap-1.5">
                  <ListChecks className="h-3.5 w-3.5 text-amber-400" />
                  Queue
                </span>
                <span className={`rounded px-1.5 py-0.5 text-[10px] ${wsConnected ? "bg-emerald-950 text-emerald-300" : "bg-zinc-800 text-zinc-400"}`}>
                  {wsConnected ? "Live" : "Offline"}
                </span>
              </div>
              <div className="space-y-1.5">
                {jobs.slice(-8).reverse().map((j) => (
                  <div key={j.id} className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-[11px]">
                    <div className="flex justify-between">
                      <span className="font-mono text-zinc-200">{j.kind}</span>
                      <span className="text-amber-300">{j.status}</span>
                    </div>
                    <div className="truncate font-mono text-[10px] text-zinc-500">{j.target_key}</div>
                    <div className="mt-1 h-1 w-full overflow-hidden rounded bg-zinc-800">
                      <div className="h-full bg-amber-500 transition-all" style={{ width: `${Math.round(j.progress * 100)}%` }} />
                    </div>
                  </div>
                ))}
                {jobs.length === 0 && <p className="text-[11px] text-zinc-500">Queue is idle.</p>}
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold">
                <Download className="h-3.5 w-3.5 text-emerald-400" />
                Exports ({exportsList.length})
              </div>
              <div className="space-y-1.5">
                {exportsList.map((ex) => (
                  <a
                    key={ex.filename}
                    href={`/api/projects/${activeProject.project_id}/files/${ex.rel_path}`}
                    download={ex.filename}
                    className="block rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-[11px] hover:border-emerald-600"
                  >
                    <div className="truncate font-mono text-emerald-300">{ex.filename}</div>
                    <div className="text-[10px] text-zinc-500">{(ex.size_bytes / 1024).toFixed(0)} KB</div>
                  </a>
                ))}
                {exportsList.length === 0 && <p className="text-[11px] text-zinc-500">No MP4 exports yet.</p>}
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold">
                <Plug className="h-3.5 w-3.5 text-amber-400" />
                Kit Plugins ({plugins.plugins.length})
              </div>
              <div className="space-y-1.5">
                {plugins.plugins.map((pl) => (
                  <div key={pl.id} className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-[11px]">
                    <div className="font-medium text-zinc-200">{pl.name}</div>
                    <div className="font-mono text-[10px] text-zinc-500">{pl.engine} · v{pl.version}</div>
                  </div>
                ))}
              </div>
            </div>
          </aside>
        </div>
      ) : (
        <main className="flex flex-1 items-center justify-center p-6">
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-8 text-center">
            <Film className="mx-auto mb-3 h-8 w-8 text-amber-400" />
            <h2 className="mb-1 text-sm font-semibold">No Project Loaded</h2>
            <p className="mb-4 text-xs text-zinc-400">
              Seed &ldquo;Crow in the Saloon&rdquo; to explore the 3D assets and 5-shot NLE timeline.
            </p>
            <button
              type="button"
              onClick={() => void handleSeedCrowSaloon()}
              className="rounded bg-amber-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
            >
              Seed Crow in the Saloon
            </button>
          </div>
        </main>
      )}
    </div>
  );
}
