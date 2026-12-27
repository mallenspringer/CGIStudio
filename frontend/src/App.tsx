import { useEffect, useRef, useState } from "react";
import {
  Box,
  Clapperboard,
  Download,
  Film,
  FolderInput,
  ListChecks,
  MessageSquare,
  Plug,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Square,
  Terminal,
} from "lucide-react";
import ModelView from "./components/ModelView";
import NewProjectModal from "./components/NewProjectModal";
import NleView from "./components/NleView";
import type {
  AnnotationPacket,
  AudioAnalysis,
  AudioChannel,
  AudioTrackRef,
  ChatMessage,
  ExportItem,
  GradingPreset,
  JobRecord,
  PluginDiscoveryResponse,
  PluginSmokeTestResult,
  ProjectPreset,
  ProjectSpec,
  RenderTierConfig,
  TransitionKind,
  VoiceStatusResponse,
  WsJobEvent,
} from "./contracts";

type ViewMode = "model" | "nle";
type DockTab = "chat" | "queue" | "plugins";

export default function App() {
  const [viewMode, setViewMode] = useState<ViewMode>("nle");
  const [dockTab, setDockTab] = useState<DockTab>("queue");
  const [activeTier, setActiveTier] = useState<string>("blocking");
  const [tiers, setTiers] = useState<Record<string, RenderTierConfig>>({});
  const [plugins, setPlugins] = useState<PluginDiscoveryResponse>({ plugins: [], errors: [] });
  const [projects, setProjects] = useState<ProjectSpec[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [annotations, setAnnotations] = useState<AnnotationPacket[]>([]);
  const [exportsList, setExportsList] = useState<ExportItem[]>([]);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatAuthorPlugin, setChatAuthorPlugin] = useState(false);
  const [chatPlugins, setChatPlugins] = useState<string[]>([]);
  const [smokeResults, setSmokeResults] = useState<Record<string, PluginSmokeTestResult>>({});
  const [smokeTestingId, setSmokeTestingId] = useState<string | null>(null);
  const [expandedLogJobId, setExpandedLogJobId] = useState<string | null>(null);
  const [jobLogText, setJobLogText] = useState<string>("");
  const [showJobHistory, setShowJobHistory] = useState<boolean>(false);
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [assetCacheBust, setAssetCacheBust] = useState<Record<string, string>>({});
  const [shotCacheBust, setShotCacheBust] = useState<Record<string, string>>({});
  const [audioAnalyses, setAudioAnalyses] = useState<Record<string, AudioAnalysis>>({});
  const fetchedAnalysisKeysRef = useRef<Set<string>>(new Set());
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatusResponse | null>(null);
  const [gradingPresets, setGradingPresets] = useState<GradingPreset[]>([]);
  const [projectPresets, setProjectPresets] = useState<ProjectPreset[]>([]);
  const [projectModalTab, setProjectModalTab] = useState<"new" | "import" | null>(null);
  const [jobEtas, setJobEtas] = useState<Record<string, number>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const activeProject = projects.find((p) => p.project_id === activeProjectId) ?? null;

  const loadStatus = async () => {
    setError(null);
    try {
      const [tRes, pRes, prRes, vRes, gRes, ppRes] = await Promise.all([
        fetch("/api/config/tiers"),
        fetch("/api/plugins"),
        fetch("/api/projects"),
        fetch("/api/voice/status"),
        fetch("/api/grading/presets"),
        fetch("/api/projects/presets"),
      ]);
      if (!tRes.ok || !pRes.ok || !prRes.ok) {
        throw new Error(`Daemon returned HTTP ${tRes.status}/${pRes.status}/${prRes.status}`);
      }
      setTiers((await tRes.json()) as Record<string, RenderTierConfig>);
      setPlugins((await pRes.json()) as PluginDiscoveryResponse);
      const projectList = (await prRes.json()) as ProjectSpec[];
      setProjects(projectList);
      setActiveProjectId((prev) => prev ?? projectList[0]?.project_id ?? null);
      if (vRes.ok) setVoiceStatus((await vRes.json()) as VoiceStatusResponse);
      if (gRes.ok) setGradingPresets((await gRes.json()) as GradingPreset[]);
      if (ppRes.ok) setProjectPresets((await ppRes.json()) as ProjectPreset[]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backend daemon unreachable.");
    }
  };

  const loadProjectExtras = async (projectId: string) => {
    try {
      const [aRes, eRes, cRes] = await Promise.all([
        fetch(`/api/projects/${projectId}/annotations`),
        fetch(`/api/projects/${projectId}/exports`),
        fetch(`/api/projects/${projectId}/chat`),
      ]);
      if (aRes.ok) setAnnotations((await aRes.json()) as AnnotationPacket[]);
      if (eRes.ok) setExportsList((await eRes.json()) as ExportItem[]);
      if (cRes.ok) {
        const body = (await cRes.json()) as { messages?: ChatMessage[] };
        setChatMessages(body.messages ?? []);
      }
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
      setChatMessages([]);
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
        if (typeof msg.eta_sec === "number") {
          setJobEtas((prev) => ({ ...prev, [msg.job_id]: msg.eta_sec! }));
        }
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
      } else if (msg.type === "annotation_created") {
        setAnnotations((prev) =>
          prev.some((a) => a.annotation_id === msg.annotation.annotation_id)
            ? prev
            : [...prev, msg.annotation],
        );
      } else if (msg.type === "chat_message") {
        setChatMessages((prev) =>
          prev.some((m) => m.id === msg.message.id) ? prev : [...prev, msg.message],
        );
      } else if (msg.type === "plugins_refreshed") {
        setPlugins({ plugins: msg.plugins, errors: msg.errors });
        if (msg.smoke_results.length > 0) {
          setSmokeResults((prev) => {
            const next = { ...prev };
            for (const r of msg.smoke_results) next[r.plugin_id] = r;
            return next;
          });
        }
        setNotice(`Kit plugins refreshed (${msg.plugins.length} loaded).`);
      } else if (msg.type === "audio_updated") {
        setProjects((prev) =>
          prev.map((p) => {
            if (p.project_id !== msg.project_id) return p;
            const exists = p.audio_tracks.some((t) => t.id === msg.track.id);
            return {
              ...p,
              audio_tracks: exists
                ? p.audio_tracks.map((t) => (t.id === msg.track.id ? msg.track : t))
                : [...p.audio_tracks, msg.track],
            };
          }),
        );
        if (msg.analysis) {
          setAudioAnalyses((prev) => ({ ...prev, [msg.track.id]: msg.analysis! }));
          setNotice(`Audio analyzed: ${msg.track.name} (${msg.analysis.bpm.toFixed(1)} BPM).`);
        }
      } else if (msg.type === "audio_deleted") {
        setProjects((prev) =>
          prev.map((p) =>
            p.project_id === msg.project_id
              ? { ...p, audio_tracks: p.audio_tracks.filter((t) => t.id !== msg.track_id) }
              : p,
          ),
        );
        setAudioAnalyses((prev) => {
          const next = { ...prev };
          delete next[msg.track_id];
          return next;
        });
      } else if (msg.type === "project_updated") {
        setProjects((prev) =>
          prev.map((p) => (p.project_id === msg.project_id ? msg.project : p)),
        );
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

  const handleRenderShot = async (shotId: string, tier: string, forceRerender = false) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/${shotId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tier, force_rerender: forceRerender }),
    });
    if (!res.ok) {
      setError(`Render shot failed: ${await res.text()}`);
      return;
    }
    setNotice(`Queued ${tier} render for ${shotId}${forceRerender ? " (force)" : ""}.`);
  };

  const handleRenderAll = async (tier: string, forceRerender = false) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/render-all`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tier, force_rerender: forceRerender }),
    });
    if (!res.ok) {
      setError(`Render all failed: ${await res.text()}`);
      return;
    }
    setNotice(`Queued full ${tier} batch render${forceRerender ? " (force)" : ""}.`);
  };

  const handleApplyGradingPreset = async (shotId: string, presetId: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/${shotId}/grading`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset_id: presetId }),
    });
    if (!res.ok) {
      setError(`Grading preset failed: ${await res.text()}`);
      return;
    }
    setNotice(`Applied grading preset '${presetId}' to ${shotId}. Re-render to preview.`);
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

  useEffect(() => {
    if (!activeProject) {
      fetchedAnalysisKeysRef.current.clear();
      setAudioAnalyses((prev) => (Object.keys(prev).length === 0 ? prev : {}));
      return;
    }
    for (const track of activeProject.audio_tracks) {
      if (!track.analysis_path) continue;
      const key = `${activeProject.project_id}:${track.id}:${track.analysis_path}`;
      if (fetchedAnalysisKeysRef.current.has(key)) continue;
      fetchedAnalysisKeysRef.current.add(key);
      void fetch(`/api/projects/${activeProject.project_id}/audio/${track.id}/analysis`)
        .then(async (res) => {
          if (!res.ok) {
            fetchedAnalysisKeysRef.current.delete(key);
            return;
          }
          const data = (await res.json()) as AudioAnalysis;
          setAudioAnalyses((prev) => ({ ...prev, [track.id]: data }));
        })
        .catch(() => {
          fetchedAnalysisKeysRef.current.delete(key);
        });
    }
  }, [activeProjectId, activeProject?.audio_tracks]);

  const handleUploadAudio = async (file: File, channel: AudioChannel = "main") => {
    if (!activeProjectId) return;
    const form = new FormData();
    form.append("file", file);
    form.append("channel", channel);
    const res = await fetch(`/api/projects/${activeProjectId}/audio/upload`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) {
      setError(`Audio upload failed: ${await res.text()}`);
      return;
    }
    const body = (await res.json()) as { track: AudioTrackRef };
    setNotice(`Imported '${body.track.name}' — analyzing BPM & waveform...`);
  };

  const handleUpdateAudioTrack = async (
    trackId: string,
    patch: Partial<Pick<AudioTrackRef, "offset_sec" | "trim_in_sec" | "trim_out_sec" | "channel" | "muted" | "volume">>,
  ) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/audio/${trackId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    if (!res.ok) setError(`Audio update failed: ${await res.text()}`);
  };

  const handleCutAudioTrack = async (trackId: string, atSec: number) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/audio/${trackId}/cut`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ at_sec: atSec }),
    });
    if (!res.ok) setError(`Audio cut failed: ${await res.text()}`);
  };

  const handleToggleAudioChannelsExpanded = async (expanded: boolean) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/settings`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ audio_channels_expanded: expanded }),
    });
    if (!res.ok) setError(`Settings update failed: ${await res.text()}`);
  };

  const handleChangeProjectFps = async (fps: number) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/settings`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fps }),
    });
    if (!res.ok) setError(`FPS update failed: ${await res.text()}`);
    else setNotice(`Project FPS updated to ${fps}.`);
  };

  const handleImportAsset = async (file: File) => {
    if (!activeProjectId) return;
    setNotice(`Importing '${file.name}' via Blender 5.2...`);
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`/api/projects/${activeProjectId}/assets/import`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) {
      setError(`Asset import failed: ${await res.text()}`);
      return;
    }
    setNotice(`Imported '${file.name}' into project.`);
  };

  const handleCutShot = async (shotId: string, atFrame: number) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/${shotId}/cut`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ at_frame: atFrame }),
    });
    if (!res.ok) setError(`Shot cut failed: ${await res.text()}`);
  };

  const handleEditShot = async (
    shotId: string,
    patch: { trim_in_frames?: number; trim_out_frames?: number },
  ) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/${shotId}/edit`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    if (!res.ok) setError(`Shot edit failed: ${await res.text()}`);
  };

  const handleReorderShots = async (shotIds: string[]) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/reorder`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ shot_ids: shotIds }),
    });
    if (!res.ok) setError(`Shot reorder failed: ${await res.text()}`);
  };

  const handleDeleteShot = async (shotId: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/shots/${shotId}`, {
      method: "DELETE",
    });
    if (!res.ok) setError(`Delete shot failed: ${await res.text()}`);
  };

  const handleUpsertTransition = async (
    fromShotId: string,
    toShotId: string,
    kind: TransitionKind,
    durationFrames: number,
  ) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/transitions`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        from_shot_id: fromShotId,
        to_shot_id: toShotId,
        kind,
        duration_frames: durationFrames,
      }),
    });
    if (!res.ok) setError(`Transition update failed: ${await res.text()}`);
  };

  const handleDeleteTransition = async (transitionId: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/transitions/${transitionId}`, {
      method: "DELETE",
    });
    if (!res.ok) setError(`Transition delete failed: ${await res.text()}`);
  };

  const handleGenerateDemoBeat = async () => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/audio/demo-beat`, {
      method: "POST",
    });
    if (!res.ok) {
      setError(`Demo beat generation failed: ${await res.text()}`);
      return;
    }
    setNotice("Generated Western Demo Beat (96 BPM) — analyzing waveform & beats...");
  };

  const handleToggleAudioMute = async (trackId: string, muted: boolean) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/audio/${trackId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ muted }),
    });
    if (!res.ok) setError(`Audio update failed: ${await res.text()}`);
  };

  const handleDeleteAudioTrack = async (trackId: string) => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/audio/${trackId}`, {
      method: "DELETE",
    });
    if (!res.ok) {
      setError(`Audio delete failed: ${await res.text()}`);
      return;
    }
    setNotice("Removed audio track.");
  };

  const handleCancelJob = async (jobId: string) => {
    if (!activeProjectId) return;
    await fetch(`/api/projects/${activeProjectId}/jobs/${jobId}/cancel`, { method: "POST" });
  };

  const handleClearJobHistory = async () => {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${activeProjectId}/jobs/history`, { method: "DELETE" });
    if (res.ok) {
      const body = (await res.json()) as { cleared: number };
      setNotice(`Cleared ${body.cleared} finished job(s) from history.`);
    }
  };

  const activeJobs = jobs
    .filter((j) => j.status === "running" || j.status === "queued")
    .sort((a, b) => {
      if (a.status !== b.status) return a.status === "running" ? -1 : 1;
      if (a.priority !== b.priority) return a.priority - b.priority;
      return a.created_at.localeCompare(b.created_at);
    });

  const finishedJobs = jobs
    .filter((j) => j.status === "succeeded" || j.status === "failed" || j.status === "canceled")
    .sort((a, b) => b.created_at.localeCompare(a.created_at));

  const handleToggleJobLog = async (jobId: string) => {
    if (!activeProjectId) return;
    if (expandedLogJobId === jobId) {
      setExpandedLogJobId(null);
      return;
    }
    setExpandedLogJobId(jobId);
    setJobLogText("Loading log...");
    const res = await fetch(`/api/projects/${activeProjectId}/jobs/${jobId}/log`);
    if (res.ok) {
      const body = (await res.json()) as { log: string };
      setJobLogText(body.log || "(empty log)");
    } else {
      setJobLogText("(failed to load log)");
    }
  };

  const handleRefreshPlugins = async () => {
    const res = await fetch("/api/plugins/refresh", { method: "POST" });
    if (res.ok) {
      setPlugins((await res.json()) as PluginDiscoveryResponse);
      setNotice("Refreshed plugin catalog from cgi-studio-kit.");
    }
  };

  const handleSmokeTestPlugin = async (pluginId: string) => {
    setSmokeTestingId(pluginId);
    try {
      const res = await fetch(`/api/plugins/${pluginId}/smoke-test`, { method: "POST" });
      if (!res.ok) {
        setError(`Smoke test failed: ${await res.text()}`);
        return;
      }
      const result = (await res.json()) as PluginSmokeTestResult;
      setSmokeResults((prev) => ({ ...prev, [pluginId]: result }));
      setNotice(
        result.passed
          ? `Plugin '${pluginId}' passed headless Blender smoke test.`
          : `Plugin '${pluginId}' failed smoke test: ${result.error ?? "see output"}`,
      );
    } finally {
      setSmokeTestingId(null);
    }
  };

  const handleSendChat = async () => {
    if (!activeProjectId || !chatInput.trim()) return;
    const text = chatInput.trim();
    setChatInput("");
    const res = await fetch(`/api/projects/${activeProjectId}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        selected_plugins: chatPlugins.map((id) => ({ plugin_id: id })),
        author_plugin_request: chatAuthorPlugin,
      }),
    });
    if (!res.ok) {
      setError(`Chat failed: ${await res.text()}`);
    }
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
            onClick={() => setProjectModalTab("new")}
            className="flex items-center gap-1 rounded bg-amber-500 px-2 py-1 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
          >
            <Plus className="h-3 w-3" />
            New Project
          </button>
          <button
            type="button"
            onClick={() => setProjectModalTab("import")}
            className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2 py-1 text-xs font-medium text-zinc-100 hover:bg-zinc-700"
          >
            <FolderInput className="h-3 w-3 text-cyan-400" />
            Import
          </button>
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
          {activeProject && (
            <select
              aria-label="Project FPS"
              value={activeProject.fps}
              onChange={(e) => void handleChangeProjectFps(Number(e.target.value))}
              className="rounded border border-zinc-700 bg-zinc-950 px-2 py-1 font-mono text-xs text-zinc-100"
              title="Change project FPS on the fly"
            >
              {[12, 24, 30, 60].map((fpsOpt) => (
                <option key={fpsOpt} value={fpsOpt}>
                  {fpsOpt} fps
                </option>
              ))}
            </select>
          )}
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
                onImportAsset={handleImportAsset}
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
                plugins={plugins.plugins}
                jobs={jobs}
                shotCacheBust={shotCacheBust}
                audioAnalyses={audioAnalyses}
                voiceStatus={voiceStatus}
                gradingPresets={gradingPresets}
                onRenderShot={handleRenderShot}
                onRenderAll={handleRenderAll}
                onApplyGradingPreset={handleApplyGradingPreset}
                onExportMp4={handleExportMp4}
                onUploadAudio={handleUploadAudio}
                onGenerateDemoBeat={handleGenerateDemoBeat}
                onToggleAudioMute={handleToggleAudioMute}
                onUpdateAudioTrack={handleUpdateAudioTrack}
                onCutAudioTrack={handleCutAudioTrack}
                onDeleteAudioTrack={handleDeleteAudioTrack}
                onToggleAudioChannelsExpanded={handleToggleAudioChannelsExpanded}
                onCutShot={handleCutShot}
                onEditShot={handleEditShot}
                onReorderShots={handleReorderShots}
                onDeleteShot={handleDeleteShot}
                onUpsertTransition={handleUpsertTransition}
                onDeleteTransition={handleDeleteTransition}
                onNotify={(m) => {
                  setError(null);
                  setNotice(m);
                }}
              />
            )}
          </div>

          {/* Right Dock: Chat | Queue | Plugins */}
          <aside className="flex w-80 shrink-0 flex-col border-l border-zinc-800 bg-zinc-900/60">
            <div className="grid shrink-0 grid-cols-3 border-b border-zinc-800 text-xs">
              {(
                [
                  ["chat", "Chat", MessageSquare],
                  ["queue", "Queue", ListChecks],
                  ["plugins", "Plugins", Plug],
                ] as [DockTab, string, typeof MessageSquare][]
              ).map(([id, label, Icon]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setDockTab(id)}
                  className={`flex items-center justify-center gap-1 py-2 font-medium transition ${
                    dockTab === id
                      ? "border-b-2 border-amber-400 bg-zinc-900 text-amber-300"
                      : "text-zinc-400 hover:text-zinc-100"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {label}
                  {id === "queue" && activeJobs.length > 0 && (
                    <span className="rounded-full bg-amber-500/20 px-1.5 py-0.5 font-mono text-[9px] text-amber-300">
                      {activeJobs.length}
                    </span>
                  )}
                </button>
              ))}
            </div>

            <div className="min-h-0 flex-1 overflow-auto p-3">
              {dockTab === "chat" && (
                <div className="flex h-full flex-col gap-2">
                  <div className="min-h-0 flex-1 space-y-2 overflow-auto">
                    {chatMessages.map((m) => (
                      <div
                        key={m.id}
                        className={`rounded border px-2.5 py-2 text-xs whitespace-pre-wrap ${
                          m.role === "user"
                            ? "border-amber-500/30 bg-amber-500/10 text-zinc-100"
                            : "border-zinc-800 bg-zinc-950 text-zinc-300"
                        }`}
                      >
                        <div className="mb-0.5 font-mono text-[9px] uppercase text-zinc-500">
                          {m.role}
                        </div>
                        {m.text}
                      </div>
                    ))}
                    {chatMessages.length === 0 && (
                      <p className="text-[11px] text-zinc-500">
                        Direct the agent across shots or ask it to homebrew a new Blender plugin in cgi-studio-kit.
                      </p>
                    )}
                  </div>

                  <div className="shrink-0 space-y-2 border-t border-zinc-800 pt-2">
                    <div className="flex flex-wrap gap-1">
                      {plugins.plugins.map((pl) => {
                        const on = chatPlugins.includes(pl.id);
                        return (
                          <button
                            key={pl.id}
                            type="button"
                            onClick={() =>
                              setChatPlugins((prev) =>
                                on ? prev.filter((x) => x !== pl.id) : [...prev, pl.id],
                              )
                            }
                            className={`rounded border px-1.5 py-0.5 font-mono text-[9px] ${
                              on ? "border-amber-500 bg-amber-500/20 text-amber-200" : "border-zinc-700 text-zinc-400"
                            }`}
                          >
                            {pl.id}
                          </button>
                        );
                      })}
                    </div>
                    <label className="flex items-center gap-1.5 text-[11px] text-zinc-400">
                      <input
                        type="checkbox"
                        checked={chatAuthorPlugin}
                        onChange={(e) => setChatAuthorPlugin(e.target.checked)}
                      />
                      Author / Revise Plugin in cgi-studio-kit
                    </label>
                    <div className="flex gap-1.5">
                      <input
                        type="text"
                        value={chatInput}
                        onChange={(e) => setChatInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.shiftKey) {
                            e.preventDefault();
                            void handleSendChat();
                          }
                        }}
                        placeholder="Ask director agent..."
                        className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-100"
                      />
                      <button
                        type="button"
                        onClick={() => void handleSendChat()}
                        className="rounded bg-amber-500 p-1.5 text-zinc-950 hover:bg-amber-400"
                      >
                        <Send className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {dockTab === "queue" && (
                <div className="space-y-4">
                  <div>
                    <div className="mb-1.5 flex items-center justify-between text-xs font-semibold">
                      <span>Active ({activeJobs.length})</span>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] ${
                          wsConnected ? "bg-emerald-950 text-emerald-300" : "bg-zinc-800 text-zinc-400"
                        }`}
                      >
                        {wsConnected ? "WS Live" : "Offline"}
                      </span>
                    </div>
                    <div className="space-y-1.5">
                      {activeJobs.map((j) => (
                        <div key={j.id} className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-[11px]">
                          <div className="flex items-center justify-between gap-1">
                            <span className="truncate font-mono text-zinc-200">{j.kind}</span>
                            <span className="text-[10px] text-amber-300">
                              {j.status === "running" && jobEtas[j.id] !== undefined
                                ? `~${Math.round(jobEtas[j.id])}s left`
                                : j.status}
                            </span>
                          </div>
                          <div className="truncate font-mono text-[10px] text-zinc-500">{j.target_key}</div>
                          <div className="mt-1 h-1 w-full overflow-hidden rounded bg-zinc-800">
                            <div
                              className="h-full bg-amber-500 transition-all"
                              style={{ width: `${Math.round(j.progress * 100)}%` }}
                            />
                          </div>
                          <div className="mt-1 flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => void handleToggleJobLog(j.id)}
                              className="flex items-center gap-1 rounded border border-zinc-700 px-1.5 py-0.5 text-[9px] text-zinc-300 hover:bg-zinc-800"
                            >
                              <Terminal className="h-2.5 w-2.5" /> Log
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleCancelJob(j.id)}
                              className="flex items-center gap-1 rounded border border-red-800 px-1.5 py-0.5 text-[9px] text-red-300 hover:bg-red-950"
                            >
                              <Square className="h-2.5 w-2.5" /> Cancel
                            </button>
                          </div>
                          {expandedLogJobId === j.id && (
                            <pre className="mt-1.5 max-h-40 overflow-auto rounded bg-black p-2 font-mono text-[9px] text-zinc-300">
                              {jobLogText}
                            </pre>
                          )}
                        </div>
                      ))}
                      {activeJobs.length === 0 && <p className="text-[11px] text-zinc-500">Queue is idle.</p>}
                    </div>
                  </div>

                  <div>
                    <div className="mb-1.5 flex items-center justify-between text-xs">
                      <button
                        type="button"
                        onClick={() => setShowJobHistory((v) => !v)}
                        className="font-semibold text-zinc-300 hover:text-zinc-100"
                      >
                        {showJobHistory ? "Hide" : "Show"} History ({finishedJobs.length})
                      </button>
                      {finishedJobs.length > 0 && (
                        <button
                          type="button"
                          onClick={() => void handleClearJobHistory()}
                          className="rounded border border-zinc-700 px-1.5 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-800"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                    {showJobHistory && (
                      <div className="space-y-1.5">
                        {finishedJobs.slice(0, 20).map((j) => (
                          <div key={j.id} className="rounded border border-zinc-800/80 bg-zinc-950/70 px-2 py-1.5 text-[11px]">
                            <div className="flex items-center justify-between gap-1">
                              <span className="truncate font-mono text-zinc-300">{j.kind}</span>
                              <span
                                className={`text-[10px] ${
                                  j.status === "failed"
                                    ? "text-red-400"
                                    : j.status === "canceled"
                                      ? "text-zinc-400"
                                      : "text-emerald-400"
                                }`}
                              >
                                {j.result_json && j.result_json.includes('"skipped": true')
                                  ? "cached"
                                  : j.status}
                              </span>
                            </div>
                            <div className="truncate font-mono text-[10px] text-zinc-500">{j.target_key}</div>
                            <div className="mt-1 flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => void handleToggleJobLog(j.id)}
                                className="flex items-center gap-1 rounded border border-zinc-700 px-1.5 py-0.5 text-[9px] text-zinc-300 hover:bg-zinc-800"
                              >
                                <Terminal className="h-2.5 w-2.5" /> Log
                              </button>
                            </div>
                            {expandedLogJobId === j.id && (
                              <pre className="mt-1.5 max-h-40 overflow-auto rounded bg-black p-2 font-mono text-[9px] text-zinc-300">
                                {jobLogText}
                              </pre>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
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
                </div>
              )}

              {dockTab === "plugins" && (
                <div className="space-y-2">
                  <div className="flex items-center gap-1.5 pb-1">
                    <button
                      type="button"
                      onClick={() => {
                        setChatPlugins([]);
                        setChatAuthorPlugin(true);
                        setChatInput("Author a new Blender plugin in cgi-studio-kit: ");
                        setDockTab("chat");
                      }}
                      className="flex-1 rounded bg-amber-500 px-2 py-1 text-[10px] font-semibold text-zinc-950 hover:bg-amber-400"
                    >
                      + New Plugin
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleRefreshPlugins()}
                      className="rounded border border-zinc-700 bg-zinc-800 px-2 py-1 text-[10px] text-zinc-200 hover:bg-zinc-700"
                    >
                      Refresh
                    </button>
                  </div>

                  {plugins.plugins.map((pl) => {
                    const smoke = smokeResults[pl.id];
                    return (
                      <div key={pl.id} className="rounded border border-zinc-800 bg-zinc-950 p-2.5 text-[11px]">
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-semibold text-zinc-100">{pl.name}</span>
                          <span className="font-mono text-[9px] text-zinc-400">
                            {pl.engine} · v{pl.version}
                          </span>
                        </div>
                        <p className="mt-1 text-[10px] text-zinc-400">{pl.description}</p>
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {pl.categories.map((cat) => (
                            <span key={cat} className="rounded bg-amber-500/10 px-1.5 py-0.5 font-mono text-[9px] text-amber-300">
                              {cat}
                            </span>
                          ))}
                        </div>
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {pl.operations.map((op) => (
                            <span key={op.id} className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[9px] text-zinc-300">
                              {op.id}
                            </span>
                          ))}
                        </div>
                        {smoke && (
                          <div
                            className={`mt-2 rounded px-1.5 py-1 font-mono text-[9px] ${
                              smoke.passed
                                ? "bg-emerald-950 text-emerald-300"
                                : "bg-red-950 text-red-300"
                            }`}
                          >
                            {smoke.passed
                              ? `PASS (${smoke.checked_operations.length} ops${smoke.manual_ui_registered ? ", UI ok" : ""})`
                              : `FAIL: ${smoke.error ?? "error"}`}
                          </div>
                        )}
                        <div className="mt-2 flex gap-1.5">
                          <button
                            type="button"
                            disabled={smokeTestingId === pl.id}
                            onClick={() => void handleSmokeTestPlugin(pl.id)}
                            className="rounded border border-zinc-700 bg-zinc-800 px-2 py-1 text-[10px] text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                          >
                            {smokeTestingId === pl.id ? "Testing..." : "Smoke Test"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setChatPlugins([pl.id]);
                              setChatAuthorPlugin(true);
                              setChatInput(`Revise plugin '${pl.id}': `);
                              setDockTab("chat");
                            }}
                            className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-200 hover:bg-amber-500/20"
                          >
                            Revise in Chat
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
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

      {projectModalTab && (
        <NewProjectModal
          presets={projectPresets}
          initialTab={projectModalTab}
          onClose={() => setProjectModalTab(null)}
          onCreated={(created) => {
            setProjects((prev) => {
              const rest = prev.filter((p) => p.project_id !== created.project_id);
              return [...rest, created].sort((a, b) => a.project_id.localeCompare(b.project_id));
            });
            setActiveProjectId(created.project_id);
            setError(null);
            setNotice(`Loaded project '${created.title}' (${created.fps} fps).`);
          }}
          onError={(msg) => setError(msg)}
        />
      )}
    </div>
  );
}
