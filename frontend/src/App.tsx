import { useEffect, useState } from "react";
import { Box, CheckCircle2, Clapperboard, Film, RefreshCw, XCircle } from "lucide-react";
import type { HealthResponse, RenderTierConfig } from "./contracts";

type ViewMode = "model" | "nle";

export default function App() {
  const [viewMode, setViewMode] = useState<ViewMode>("nle");
  const [activeTier, setActiveTier] = useState<string>("blocking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [tiers, setTiers] = useState<Record<string, RenderTierConfig>>({});
  const [error, setError] = useState<string | null>(null);

  const loadStatus = async () => {
    setError(null);
    try {
      const [hRes, tRes] = await Promise.all([
        fetch("/api/health"),
        fetch("/api/config/tiers"),
      ]);
      if (!hRes.ok || !tRes.ok) {
        throw new Error(`Daemon returned HTTP ${hRes.status}/${tRes.status}`);
      }
      setHealth((await hRes.json()) as HealthResponse);
      setTiers((await tRes.json()) as Record<string, RenderTierConfig>);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backend daemon unreachable.");
    }
  };

  useEffect(() => {
    void loadStatus();
  }, []);

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-100">
      {/* Top Bar */}
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-zinc-800 bg-zinc-900 px-4">
        <div className="flex items-center gap-3">
          <Film className="h-5 w-5 text-amber-400" />
          <span className="font-semibold tracking-tight">CGIStudio</span>
          <span className="rounded bg-zinc-800 px-2 py-0.5 text-xs text-zinc-400">
            M0 Bootstrap
          </span>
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

      {/* Main Content */}
      <main className="grid flex-1 grid-cols-1 gap-6 overflow-auto p-6 lg:grid-cols-2">
        <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5">
          <h2 className="mb-1 text-sm font-semibold text-zinc-100">
            Local Daemon &amp; Toolchain Status
          </h2>
          <p className="mb-4 text-xs text-zinc-400">
            Connected to <code className="text-amber-300">/api/health</code> (loopback daemon on port 8420).
          </p>

          {error && (
            <div className="mb-4 rounded border border-red-900/70 bg-red-950/50 px-3 py-2 text-xs text-red-200">
              {error} — start the backend with{" "}
              <code>backend\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8420</code>
            </div>
          )}

          <div className="space-y-2">
            {health ? (
              Object.entries(health.tools).map(([name, info]) => (
                <div
                  key={name}
                  className="flex items-center justify-between rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs"
                >
                  <div className="flex items-center gap-2">
                    {info.available ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : (
                      <XCircle className="h-4 w-4 text-red-400" />
                    )}
                    <span className="font-medium text-zinc-200">{name}</span>
                  </div>
                  <span className="max-w-[60%] truncate font-mono text-[11px] text-zinc-400">
                    {info.path}
                  </span>
                </div>
              ))
            ) : (
              <p className="text-xs text-zinc-500">
                Waiting for daemon response...
              </p>
            )}
          </div>
        </section>

        <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5">
          <h2 className="mb-1 text-sm font-semibold text-zinc-100">
            Render Tiers (GTX 1660 Ti — 6 GB VRAM)
          </h2>
          <p className="mb-4 text-xs text-zinc-400">
            Active workspace mode: <span className="font-medium text-amber-300">{viewMode === "model" ? "3D Model View" : "NLE View"}</span> (coming online in M2/M3).
          </p>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {Object.entries(tiers).map(([name, cfg]) => (
              <button
                key={name}
                type="button"
                onClick={() => setActiveTier(name)}
                className={`rounded border p-3 text-left text-xs transition ${
                  activeTier === name
                    ? "border-amber-500 bg-amber-500/10"
                    : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                }`}
              >
                <div className="flex items-center justify-between font-semibold text-zinc-100">
                  <span>{name}</span>
                  <span className="text-[11px] font-normal text-zinc-400">
                    {cfg.width}×{cfg.height}
                  </span>
                </div>
                <div className="mt-1 text-[11px] text-zinc-400">
                  {cfg.engine} · {cfg.samples} spp · {cfg.fps} fps · GOP {cfg.proxy_gop}
                </div>
              </button>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
