import { useRef, useState } from "react";
import { FolderInput, Plus, Upload, X } from "lucide-react";
import type { ProjectPreset, ProjectSpec } from "../contracts";

interface NewProjectModalProps {
  presets: ProjectPreset[];
  initialTab?: "new" | "import";
  onClose: () => void;
  onCreated: (project: ProjectSpec) => void;
  onError: (msg: string) => void;
}

export default function NewProjectModal({
  presets,
  initialTab = "new",
  onClose,
  onCreated,
  onError,
}: NewProjectModalProps) {
  const [tab, setTab] = useState<"new" | "import">(initialTab);
  const [title, setTitle] = useState("");
  const [conceptPrompt, setConceptPrompt] = useState("");
  const [presetId, setPresetId] = useState<string>(presets[0]?.id ?? "cinematic_24");
  const [fps, setFps] = useState<number>(presets[0]?.fps ?? 24);
  const [expandAudioChannels, setExpandAudioChannels] = useState(false);
  const [startAgentPlanning, setStartAgentPlanning] = useState(true);
  const [folderPath, setFolderPath] = useState("");
  const [importTitle, setImportTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const selectedPreset = presets.find((p) => p.id === presetId) ?? null;

  const handlePresetChange = (id: string) => {
    setPresetId(id);
    const found = presets.find((p) => p.id === id);
    if (found) setFps(found.fps);
  };

  const handleCreateProject = async () => {
    if (!title.trim()) {
      onError("Please enter a project title.");
      return;
    }
    setBusy(true);
    try {
      const res = await fetch("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: title.trim(),
          concept_prompt: conceptPrompt.trim(),
          preset_id: presetId,
          fps: Math.max(1, Math.round(fps || 24)),
          default_backend: selectedPreset?.default_backend ?? "blender",
          audio_channels_expanded: expandAudioChannels,
          scaffold_starter: true,
          start_agent_planning: startAgentPlanning && Boolean(conceptPrompt.trim()),
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      onCreated((await res.json()) as ProjectSpec);
      onClose();
    } catch (err) {
      onError(`Create project failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleImportFolder = async () => {
    if (!folderPath.trim()) {
      onError("Please enter a folder path.");
      return;
    }
    setBusy(true);
    try {
      const res = await fetch("/api/projects/import-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          folder_path: folderPath.trim(),
          title: importTitle.trim() || null,
          fps: Math.max(1, Math.round(fps || 24)),
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      onCreated((await res.json()) as ProjectSpec);
      onClose();
    } catch (err) {
      onError(`Import folder failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleImportModelFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      if (importTitle.trim()) form.append("title", importTitle.trim());
      form.append("fps", String(Math.max(1, Math.round(fps || 24))));
      const res = await fetch("/api/projects/import-model", { method: "POST", body: form });
      if (!res.ok) throw new Error(await res.text());
      onCreated((await res.json()) as ProjectSpec);
      onClose();
    } catch (err) {
      onError(`Import model failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-lg border border-zinc-700 bg-zinc-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <button
              type="button"
              onClick={() => setTab("new")}
              className={`flex items-center gap-1 rounded px-2.5 py-1 text-xs ${
                tab === "new" ? "bg-amber-500 text-zinc-950" : "bg-zinc-800 text-zinc-300"
              }`}
            >
              <Plus className="h-3.5 w-3.5" /> New Project
            </button>
            <button
              type="button"
              onClick={() => setTab("import")}
              className={`flex items-center gap-1 rounded px-2.5 py-1 text-xs ${
                tab === "import" ? "bg-amber-500 text-zinc-950" : "bg-zinc-800 text-zinc-300"
              }`}
            >
              <FolderInput className="h-3.5 w-3.5" /> Import Existing
            </button>
          </div>
          <button type="button" onClick={onClose} className="rounded p-1 text-zinc-400 hover:bg-zinc-800">
            <X className="h-4 w-4" />
          </button>
        </div>

        {tab === "new" ? (
          <div className="space-y-3 p-4 text-xs">
            <div>
              <label className="mb-1 block font-medium text-zinc-300">Project Title</label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Midnight Train Heist"
                className="w-full rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
              />
            </div>

            <div>
              <label className="mb-1 block font-medium text-zinc-300">Starting Prompt / Concept</label>
              <textarea
                rows={3}
                value={conceptPrompt}
                onChange={(e) => setConceptPrompt(e.target.value)}
                placeholder="Describe the scene, mood, characters, and shots you want to direct..."
                className="w-full rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
              />
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2">
                <label className="mb-1 block font-medium text-zinc-300">Starting Preset</label>
                <select
                  value={presetId}
                  onChange={(e) => handlePresetChange(e.target.value)}
                  className="w-full rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-zinc-100"
                >
                  {presets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block font-medium text-zinc-300">FPS</label>
                <input
                  type="number"
                  min={6}
                  max={120}
                  value={fps}
                  onChange={(e) => setFps(Number(e.target.value))}
                  className="w-full rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-zinc-100"
                />
              </div>
            </div>

            {selectedPreset && (
              <p className="text-[11px] text-zinc-400">{selectedPreset.description}</p>
            )}

            <div className="space-y-1.5 pt-1 text-[11px] text-zinc-300">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={expandAudioChannels}
                  onChange={(e) => setExpandAudioChannels(e.target.checked)}
                />
                Start with built-in audio lanes (Dialog, Narration, Foley, Music) instead of 1 clean track
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={startAgentPlanning}
                  onChange={(e) => setStartAgentPlanning(e.target.checked)}
                />
                Send starting prompt to Director Chat automatically
              </label>
            </div>

            <div className="flex justify-end gap-2 border-t border-zinc-800 pt-3">
              <button
                type="button"
                onClick={onClose}
                className="rounded border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-zinc-200 hover:bg-zinc-700"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleCreateProject()}
                className="rounded bg-amber-500 px-3 py-1.5 font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
              >
                {busy ? "Creating..." : "Create Project"}
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-3 p-4 text-xs">
            <p className="text-[11px] text-zinc-400">
              Import an existing CGIStudio project folder, a directory containing `.blend`/`.glb`/`.obj`/`.fbx`
              models, or upload a single human-created 3D model to start a project around it.
            </p>
            <div>
              <label className="mb-1 block font-medium text-zinc-300">Project Title (optional)</label>
              <input
                type="text"
                value={importTitle}
                onChange={(e) => setImportTitle(e.target.value)}
                placeholder="Defaults to folder or filename"
                className="w-full rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
              />
            </div>

            <div className="rounded border border-zinc-800 bg-zinc-950/60 p-3 space-y-2">
              <div className="font-medium text-zinc-200">From Local Folder</div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={folderPath}
                  onChange={(e) => setFolderPath(e.target.value)}
                  placeholder="C:\Users\...\MyBlenderProject"
                  className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 font-mono text-[11px] text-zinc-100"
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleImportFolder()}
                  className="rounded bg-amber-500 px-3 py-1.5 font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
                >
                  Import Folder
                </button>
              </div>
            </div>

            <div className="rounded border border-zinc-800 bg-zinc-950/60 p-3 space-y-2">
              <div className="font-medium text-zinc-200">From Single 3D Model (.blend / .glb / .obj / .fbx)</div>
              <input
                ref={fileRef}
                type="file"
                accept=".blend,.glb,.gltf,.obj,.fbx"
                onChange={(e) => void handleImportModelFile(e)}
                className="hidden"
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => fileRef.current?.click()}
                className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-800 px-3 py-1.5 font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50"
              >
                <Upload className="h-3.5 w-3.5 text-cyan-400" />
                {busy ? "Importing via Blender..." : "Choose Model File"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
