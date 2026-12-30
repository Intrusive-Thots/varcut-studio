"use client";

import { Cpu, Film, KeyRound, Plus, Server, Sparkles } from "lucide-react";
import type { Health, RuntimeMode } from "../lib/types";
import { Segmented, Switch } from "./ui/Controls";

interface HeaderProps {
  health: Health | null;
  workerOnline: boolean;
  hasJob: boolean;
  onModeChange: (mode: RuntimeMode) => void;
  onDryRunToggle: (val: boolean) => void;
  onNewProject: () => void;
}

export function Header({
  health,
  workerOnline,
  hasJob,
  onModeChange,
  onDryRunToggle,
  onNewProject,
}: HeaderProps) {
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
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 px-4 py-2.5 sm:px-6 xl:flex-nowrap">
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
