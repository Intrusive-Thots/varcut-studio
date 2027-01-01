"use client";

import {
  ChevronDown,
  Cpu,
  Film,
  FolderClock,
  KeyRound,
  Plus,
  Server,
  Sliders,
  Sparkles,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type {
  AudioProvider,
  Health,
  Job,
  ProviderConfig,
  RuntimeMode,
  VideoProvider,
  VisionProvider,
} from "../lib/types";
import { Segmented, Switch } from "./ui/Controls";

interface HeaderProps {
  health: Health | null;
  workerOnline: boolean;
  hasJob: boolean;
  recentJobs: Job[];
  currentJobId: string | null;
  onModeChange: (mode: RuntimeMode) => void;
  onDryRunToggle: (val: boolean) => void;
  onUpdateProviderConfig: (patch: Partial<ProviderConfig>) => void;
  onSelectJob: (jobId: string) => void;
  onNewProject: () => void;
}

const LOCAL_ML_ITEMS: { key: keyof Health["local_models"]; label: string }[] = [
  { key: "torch", label: "PyTorch" },
  { key: "transformers", label: "Transformers" },
  { key: "sam2", label: "SAM 2.1" },
  { key: "faster_whisper", label: "Whisper" },
  { key: "demucs", label: "Demucs" },
  { key: "kokoro", label: "Kokoro TTS" },
];

const CLOUD_KEY_ITEMS: { key: keyof Health["keys"]; label: string }[] = [
  { key: "fal", label: "FAL_KEY" },
  { key: "gemini", label: "GEMINI_API_KEY" },
  { key: "elevenlabs", label: "ELEVENLABS" },
  { key: "runway", label: "RUNWAY" },
  { key: "hf", label: "HF_TOKEN" },
];

export function Header({
  health,
  workerOnline,
  hasJob,
  recentJobs,
  currentJobId,
  onModeChange,
  onDryRunToggle,
  onUpdateProviderConfig,
  onSelectJob,
  onNewProject,
}: HeaderProps) {
  const [openMenu, setOpenMenu] = useState<"engines" | "projects" | null>(null);
  const menuHostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!openMenu) return;
    const handleDown = (e: MouseEvent) => {
      if (menuHostRef.current && !menuHostRef.current.contains(e.target as Node)) {
        setOpenMenu(null);
      }
    };
    document.addEventListener("mousedown", handleDown);
    return () => document.removeEventListener("mousedown", handleDown);
  }, [openMenu]);

  const mode: RuntimeMode = health?.config.mode ?? "hybrid";
  const dryRun = health?.config.dry_run ?? false;

  const activeCloudKeys = health
    ? [
        health.keys.fal && "fal",
        health.keys.gemini && "Gemini",
        health.keys.elevenlabs && "11Labs",
        health.keys.runway && "Runway",
      ].filter(Boolean)
    : [];

  const gpuFull = health?.gpu ? health.gpu.split(",")[0].trim() : null;
  const gpuShort = gpuFull
    ? gpuFull
        .replace(/\(R\)|\(TM\)/g, "")
        .replace(/\bGraphics\b/i, "")
        .replace(/\s+/g, " ")
        .trim()
    : "CPU Mode";

  return (
    <header className="sticky top-0 z-30 border-b border-studio-border bg-studio-bg/90 backdrop-blur-md">
      <div
        ref={menuHostRef}
        className="relative mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 px-4 py-2.5 sm:px-6 xl:flex-nowrap"
      >
        <div className="flex shrink-0 items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-studio-borderStrong bg-studio-elevated text-accent shadow-inner">
            <Film className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="font-display text-base font-bold tracking-tight text-studio-text sm:text-lg whitespace-nowrap">
                VarCut Studio
              </h1>
              <span className="rounded border border-studio-border bg-studio-panel px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-studio-muted">
                v0.1
              </span>
            </div>
            <p className="text-[11px] text-studio-muted whitespace-nowrap">
              AI Video Variable Editor
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 xl:flex-nowrap">
          <div className="flex items-center gap-1.5">
            <span className="hidden text-[11px] font-medium uppercase tracking-wider text-studio-muted 2xl:inline">
              Provider
            </span>
            <Segmented<RuntimeMode>
              id="provider-mode-toggle"
              value={mode}
              size="sm"
              options={[
                { value: "hybrid", label: "Hybrid" },
                { value: "free_local", label: "Free Local" },
                { value: "optimal_cloud", label: "Optimal Cloud" },
              ]}
              onChange={onModeChange}
            />
          </div>

          <div className="flex min-h-[36px] items-center gap-2 rounded-lg border border-studio-border bg-studio-panel px-2.5 py-1">
            <Switch
              id="dry-run-toggle"
              checked={dryRun}
              onChange={onDryRunToggle}
              label="Dry-Run"
            />
          </div>

          <button
            id="engines-popover-btn"
            type="button"
            disabled={!workerOnline || !health}
            onClick={() =>
              setOpenMenu((prev) => (prev === "engines" ? null : "engines"))
            }
            className={`inline-flex min-h-[36px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 py-1.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
              openMenu === "engines"
                ? "border-accent/60 bg-accent/10 text-accent"
                : "border-studio-border bg-studio-panel text-studio-text hover:border-studio-borderStrong"
            }`}
          >
            <Sliders className="h-3.5 w-3.5 text-accent" />
            Engines
            <ChevronDown
              className={`h-3 w-3 text-studio-muted transition-transform ${
                openMenu === "engines" ? "rotate-180" : ""
              }`}
            />
          </button>

          {recentJobs.length > 0 && (
            <button
              id="recent-projects-btn"
              type="button"
              onClick={() =>
                setOpenMenu((prev) => (prev === "projects" ? null : "projects"))
              }
              className={`inline-flex min-h-[36px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                openMenu === "projects"
                  ? "border-accent/60 bg-accent/10 text-accent"
                  : "border-studio-border bg-studio-panel text-studio-text hover:border-studio-borderStrong"
              }`}
            >
              <FolderClock className="h-3.5 w-3.5 text-accent" />
              Projects ({recentJobs.length})
              <ChevronDown
                className={`h-3 w-3 text-studio-muted transition-transform ${
                  openMenu === "projects" ? "rotate-180" : ""
                }`}
              />
            </button>
          )}

          <div className="flex items-center gap-1.5 text-[11px]">
            <StatusChip
              ok={workerOnline}
              warn={!workerOnline}
              icon={<Server className="h-3 w-3" />}
              label={workerOnline ? ":8000" : "Offline"}
              title={workerOnline ? "FastAPI worker online on port 8000" : "FastAPI worker offline"}
            />
            {health && (
              <div className="hidden items-center gap-1.5 xl:flex">
                <StatusChip
                  ok={health.ffmpeg}
                  icon={<Sparkles className="h-3 w-3" />}
                  label="FFmpeg"
                />
                <StatusChip
                  ok={health.comfyui_online}
                  icon={<Cpu className="h-3 w-3" />}
                  label={health.comfyui_online ? "ComfyUI :8188" : "ComfyUI Idle"}
                />
                <StatusChip
                  ok={Boolean(health.gpu)}
                  icon={<Cpu className="h-3 w-3" />}
                  label={gpuShort}
                  title={health.gpu || "CPU Mode"}
                />
                <StatusChip
                  ok={activeCloudKeys.length > 0}
                  icon={<KeyRound className="h-3 w-3" />}
                  label={
                    activeCloudKeys.length > 0
                      ? activeCloudKeys.join(" · ")
                      : "No Keys"
                  }
                  title={
                    activeCloudKeys.length > 0
                      ? `Cloud keys active: ${activeCloudKeys.join(", ")}`
                      : "No cloud API keys configured"
                  }
                />
              </div>
            )}
          </div>

          {hasJob && (
            <button
              id="new-project-btn"
              type="button"
              onClick={onNewProject}
              className="inline-flex min-h-[36px] shrink-0 items-center gap-1.5 rounded-lg border border-studio-borderStrong bg-studio-elevated px-3 py-1.5 text-xs font-medium text-studio-text whitespace-nowrap transition hover:border-accent/60 hover:text-white"
            >
              <Plus className="h-3.5 w-3.5 text-accent" />
              New Project
            </button>
          )}
        </div>

        {/* Per-Stage Engine Matrix Popover */}
        {openMenu === "engines" && health && (
          <div
            id="engines-popover"
            className="absolute right-4 top-full z-40 mt-2 w-[360px] max-w-[calc(100vw-2rem)] rounded-xl border border-studio-borderStrong bg-studio-panel p-4 shadow-2xl sm:right-6"
          >
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h3 className="font-display text-xs font-semibold uppercase tracking-wider text-studio-text">
                  Per-Stage Engine Overrides
                </h3>
                <p className="text-[11px] text-studio-dim">
                  Overrides {mode.replace("_", " ")} auto-selection
                </p>
              </div>
              <button
                type="button"
                aria-label="Close engines panel"
                onClick={() => setOpenMenu(null)}
                className="rounded p-1 text-studio-dim hover:bg-white/5 hover:text-studio-text"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="vision-provider-select"
                  className="text-xs text-studio-muted"
                >
                  Vision Discovery
                </label>
                <select
                  id="vision-provider-select"
                  value={health.config.vision}
                  onChange={(e) =>
                    onUpdateProviderConfig({
                      vision: e.target.value as VisionProvider,
                    })
                  }
                  className="w-44 rounded-lg border border-studio-border bg-studio-inset px-2.5 py-1.5 text-xs text-studio-text outline-none focus:border-accent"
                >
                  <option value="auto">Auto (Mode Default)</option>
                  <option value="local">Local · Qwen2.5-VL</option>
                  <option value="cloud">Cloud · Gemini 2.5 Flash</option>
                  <option value="mock">Mock · Pixel Salience</option>
                </select>
              </div>

              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="video-provider-select"
                  className="text-xs text-studio-muted"
                >
                  Video Renderer
                </label>
                <select
                  id="video-provider-select"
                  value={health.config.video}
                  onChange={(e) =>
                    onUpdateProviderConfig({
                      video: e.target.value as VideoProvider,
                    })
                  }
                  className="w-44 rounded-lg border border-studio-border bg-studio-inset px-2.5 py-1.5 text-xs text-studio-text outline-none focus:border-accent"
                >
                  <option value="auto">Auto (Mode Default)</option>
                  <option value="comfyui">Local · ComfyUI Wan 2.2</option>
                  <option value="fal">Cloud · fal.ai Kling O1</option>
                  <option value="runway">Cloud · Runway Aleph 2.0</option>
                  <option value="mock">Mock · FFmpeg Masked</option>
                </select>
              </div>

              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="audio-provider-select"
                  className="text-xs text-studio-muted"
                >
                  Audio Studio
                </label>
                <select
                  id="audio-provider-select"
                  value={health.config.audio}
                  onChange={(e) =>
                    onUpdateProviderConfig({
                      audio: e.target.value as AudioProvider,
                    })
                  }
                  className="w-44 rounded-lg border border-studio-border bg-studio-inset px-2.5 py-1.5 text-xs text-studio-text outline-none focus:border-accent"
                >
                  <option value="auto">Auto (Mode Default)</option>
                  <option value="local">Local · Demucs + Kokoro</option>
                  <option value="elevenlabs">Cloud · ElevenLabs</option>
                  <option value="mock">Mock · FFmpeg Synth</option>
                </select>
              </div>
            </div>

            <div className="mt-4 space-y-2.5 border-t border-studio-border/60 pt-3">
              <div>
                <p className="mb-1.5 text-[10px] font-medium uppercase tracking-wider text-studio-dim">
                  Local ML Stack
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {LOCAL_ML_ITEMS.map((item) => {
                    const ready = health.local_models[item.key];
                    return (
                      <span
                        key={item.key}
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                          ready
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                            : "border-studio-border bg-studio-inset text-studio-dim"
                        }`}
                      >
                        {item.label}
                      </span>
                    );
                  })}
                </div>
              </div>

              <div>
                <p className="mb-1.5 text-[10px] font-medium uppercase tracking-wider text-studio-dim">
                  Cloud API Keys
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {CLOUD_KEY_ITEMS.map((item) => {
                    const ready = health.keys[item.key];
                    return (
                      <span
                        key={item.key}
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                          ready
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                            : "border-studio-border bg-studio-inset text-studio-dim"
                        }`}
                      >
                        {item.label}
                      </span>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Recent Projects Popover */}
        {openMenu === "projects" && (
          <div
            id="recent-projects-popover"
            className="absolute right-4 top-full z-40 mt-2 w-[340px] max-w-[calc(100vw-2rem)] rounded-xl border border-studio-borderStrong bg-studio-panel p-3 shadow-2xl sm:right-6"
          >
            <div className="mb-2 flex items-center justify-between px-1">
              <h3 className="font-display text-xs font-semibold uppercase tracking-wider text-studio-text">
                Recent Projects
              </h3>
              <button
                type="button"
                aria-label="Close projects panel"
                onClick={() => setOpenMenu(null)}
                className="rounded p-1 text-studio-dim hover:bg-white/5 hover:text-studio-text"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="max-h-64 space-y-1.5 overflow-y-auto">
              {recentJobs.map((j) => {
                const active = j.id === currentJobId;
                return (
                  <button
                    key={j.id}
                    type="button"
                    onClick={() => {
                      setOpenMenu(null);
                      onSelectJob(j.id);
                    }}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left transition ${
                      active
                        ? "border-accent/60 bg-accent/10"
                        : "border-studio-border bg-studio-inset hover:border-studio-borderStrong"
                    }`}
                  >
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-studio-text">
                        {j.video.filename}
                      </p>
                      <p className="font-mono text-[10px] text-studio-dim">
                        {j.video.width}×{j.video.height} · {j.variables.length} vars
                      </p>
                    </div>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                        j.status === "done"
                          ? "bg-emerald-500/15 text-emerald-300"
                          : "bg-studio-elevated text-studio-muted"
                      }`}
                    >
                      {j.status}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </header>
  );
}

function StatusChip({
  ok,
  warn = false,
  icon,
  label,
  title,
}: {
  ok: boolean;
  warn?: boolean;
  icon: React.ReactNode;
  label: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono whitespace-nowrap ${
        ok
          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
          : warn
          ? "border-amber-500/45 bg-amber-500/15 text-amber-200"
          : "border-studio-border bg-studio-panel text-studio-muted"
      }`}
    >
      <span
        className={`h-1.5 w-1.5 shrink-0 rounded-full ${
          ok ? "bg-emerald-400" : warn ? "bg-amber-400" : "bg-studio-muted"
        }`}
      />
      {icon}
      <span className="max-w-[140px] truncate">{label}</span>
    </span>
  );
}
