import { useEffect, useState } from "react";
import {
  Box,
  CheckCircle2,
  Clapperboard,
  Film,
  FolderPlus,
  ListChecks,
  Plug,
  RefreshCw,
  Sparkles,
  XCircle,
} from "lucide-react";
import ModelView from "./components/ModelView";
import type {
  HealthResponse,
  JobRecord,
  PluginDiscoveryResponse,
  ProjectSpec,
  RenderTierConfig,
  WsJobEvent,
} from "./contracts";

type ViewMode = "model" | "nle";

export default function App() {
  const [viewMode, setViewMode] = useState<ViewMode>("model");
  const [activeTier, setActiveTier] = useState<string>("blocking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [tiers, setTiers] = useState<Record<string, RenderTierConfig>>({});
  const [plugins, setPlugins] = useState<PluginDiscoveryResponse>({ plugins: [], errors: [] });
  const [projects, setProjects] = useState<ProjectSpec[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [newProjectTitle, setNewProjectTitle] = useState<string>("");
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [assetCacheBust, setAssetCacheBust] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const activeProject = projects.find((p) => p.project_id === activeProjectId) ?? null;

  const loadStatus = async () => {
    setError(null);
    try {
      const [hRes, tRes, pRes, prRes] = await Promise.all([
        fetch("/api/health"),
        fetch("/api/config/tiers"),
        fetch("/api/plugins"),
        fetch("/api/projects"),
      ]);
      if (!hRes.ok || !tRes.ok || !pRes.ok || !prRes.ok) {
        throw new Error(`Daemon returned HTTP ${hRes.status}/${tRes.status}/${pRes.status}/${prRes.status}`);
      }
      setHealth((await hRes.json()) as HealthResponse);
      setTiers((await tRes.json()) as Record<string, RenderTierConfig>);
      setPlugins((await pRes.json()) as PluginDiscoveryResponse);
      const projectList = (await prRes.json()) as ProjectSpec[];
      setProjects(projectList);
      setActiveProjectId((prev) => prev ?? projectList[0]?.project_id ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backend daemon unreachable.");
    }
  };

  useEffect(() => {
    void loadStatus();
  }, []);

  useEffect(() => {
    if (!activeProjectId) {
      setJobs([]);
      setWsConnected(false);
      return;
    }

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
        setNotice(`Asset '${msg.asset_id}' rebuilt and refreshed in Model View.`);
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
    setViewMode("model");
    setNotice("Loaded 'Crow in the Saloon' (2 assets, 5 shots).");
  };

  const handleCreateProject = async () => {
    const title = newProjectTitle.trim();
    if (!title) return;
    const slug = title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48);
    if (!slug) return;

    const res = await fetch("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_id: slug, title, fps: 24 }),
    });
    if (!res.ok) {
      setError(`Create project failed: ${await res.text()}`);
      return;
    }
    const created = (await res.json()) as ProjectSpec;
    setProjects((prev) => [...prev, created].sort((a, b) => a.project_id.localeCompare(b.project_id)));
    setActiveProjectId(created.project_id);
    setNewProjectTitle("");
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

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-100">
      {/* Top Bar */}
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-zinc-800 bg-zinc-900 px-4">
        <div className="flex items-center gap-3">
          <Film className="h-5 w-5 text-amber-400" />
          <span className="font-semibold tracking-tight">CGIStudio</span>
          <span className="rounded bg-zinc-800 px-2 py-0.5 text-xs text-zinc-400">
            M2 Model View
          </span>
          <button
            type="button"
            onClick={() => void handleSeedCrowSaloon()}
            className="flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-xs font-medium text-amber-200 hover:bg-amber-500/20"
          >
            <Sparkles className="h-3 w-3" />
            Seed Crow in the Saloon
          </button>
        </div>

        <div className="flex items-center gap-1 rounded-md bg-zinc-950 p-1">
          <button
            type="button"
            onClick={() => setViewMode("model")}
            className={`flex items-center gap-1.5 rounded px-3 py-1 text-xs font-medium transition ${
              viewMode === "model"
                ? "bg-amber-500 text-zinc-950"
                : "text-zinc-400 hover:text-zinc-100"
            }`}
          >
            <Box className="h-3.5 w-3.5" />
            Model View
          </button>
          <button
            type="button"
            onClick={() => setViewMode("nle")}
            className={`flex items-center gap-1.5 rounded px-3 py-1 text-xs font-medium transition ${
              viewMode === "nle"
                ? "bg-amber-500 text-zinc-950"
                : "text-zinc-400 hover:text-zinc-100"
            }`}
          >
            <Clapperboard className="h-3.5 w-3.5" />
            NLE View
          </button>
        </div>

        <div className="flex items-center gap-2">
          <label className="text-xs text-zinc-400" htmlFor="tier-select">
            Tier
          </label>
          <select
            id="tier-select"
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

      {viewMode === "model" && activeProject ? (
        <div className="flex min-h-0 flex-1">
          <div className="min-w-0 flex-1">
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
          </div>
          <aside className="flex w-72 shrink-0 flex-col gap-3 overflow-auto border-l border-zinc-800 bg-zinc-900/60 p-3">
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
                  </div>
                ))}
                {jobs.length === 0 && <p className="text-[11px] text-zinc-500">Queue is idle.</p>}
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
        <main className="grid flex-1 grid-cols-1 gap-5 overflow-auto p-5 lg:grid-cols-2">
          {/* Projects */}
          <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <FolderPlus className="h-4 w-4 text-amber-400" />
                Projects
              </h2>
              <span className="text-[11px] text-zinc-400">{projects.length} local</span>
            </div>

            <div className="mb-3 flex gap-2">
              <input
                type="text"
                value={newProjectTitle}
                onChange={(e) => setNewProjectTitle(e.target.value)}
                placeholder="New project title..."
                className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100 placeholder:text-zinc-500"
              />
              <button
                type="button"
                onClick={() => void handleCreateProject()}
                className="rounded bg-amber-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
              >
                Create
              </button>
            </div>

            <div className="space-y-1.5">
              {projects.map((p) => (
                <button
                  key={p.project_id}
                  type="button"
                  onClick={() => setActiveProjectId(p.project_id)}
                  className={`flex w-full items-center justify-between rounded border px-3 py-2 text-left text-xs ${
                    activeProjectId === p.project_id
                      ? "border-amber-500 bg-amber-500/10"
                      : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                  }`}
                >
                  <span className="font-medium text-zinc-100">{p.title}</span>
                  <span className="font-mono text-[11px] text-zinc-400">
                    {p.scenes.length}s / {p.shots.length}sh · {p.fps}fps
                  </span>
                </button>
              ))}
              {projects.length === 0 && (
                <p className="text-xs text-zinc-500">
                  No projects yet. Click &ldquo;Seed Crow in the Saloon&rdquo; above or create one.
                </p>
              )}
            </div>
          </section>

          {/* Live Queue */}
          <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <ListChecks className="h-4 w-4 text-amber-400" />
                Job Queue {activeProjectId ? `· ${activeProjectId}` : ""}
              </h2>
              <span className={`rounded px-2 py-0.5 text-[10px] font-medium ${wsConnected ? "bg-emerald-950 text-emerald-300" : "bg-zinc-800 text-zinc-400"}`}>
                {wsConnected ? "WS Live" : "WS Offline"}
              </span>
            </div>

            <div className="space-y-1.5">
              {jobs.map((job) => (
                <div key={job.id} className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-zinc-200">
                      {job.kind} <span className="font-mono text-zinc-400">({job.target_key})</span>
                    </span>
                    <span className="text-[11px] text-amber-300">{job.status}</span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded bg-zinc-800">
                    <div className="h-full bg-amber-500 transition-all" style={{ width: `${Math.round(job.progress * 100)}%` }} />
                  </div>
                </div>
              ))}
              {jobs.length === 0 && (
                <p className="text-xs text-zinc-500">{activeProjectId ? "Queue is idle." : "Select a project to stream jobs."}</p>
              )}
            </div>
          </section>

          {/* Discovered Plugins */}
          <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <Plug className="h-4 w-4 text-amber-400" />
                Kit Plugins (cgi-studio-kit)
              </h2>
              <span className="text-[11px] text-zinc-400">{plugins.plugins.length} loaded</span>
            </div>

            <div className="space-y-2">
              {plugins.plugins.map((pl) => (
                <div key={pl.id} className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-zinc-100">{pl.name}</span>
                    <span className="font-mono text-[10px] text-zinc-400">
                      {pl.engine} · v{pl.version}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-zinc-400">{pl.description}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {pl.operations.map((op) => (
                      <span key={op.id} className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-300">
                        {op.id}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Toolchain */}
          <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
            <h2 className="mb-3 text-sm font-semibold text-zinc-100">Toolchain &amp; Render Tiers</h2>
            <div className="space-y-1.5">
              {health &&
                Object.entries(health.tools).map(([name, info]) => (
                  <div key={name} className="flex items-center justify-between rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs">
                    <div className="flex items-center gap-2">
                      {info.available ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> : <XCircle className="h-3.5 w-3.5 text-red-400" />}
                      <span className="font-medium text-zinc-200">{name}</span>
                    </div>
                    <span className="max-w-[60%] truncate font-mono text-[10px] text-zinc-400">{info.path}</span>
                  </div>
                ))}
            </div>
          </section>
        </main>
      )}
    </div>
  );
}
