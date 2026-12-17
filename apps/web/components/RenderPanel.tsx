"use client";

import {
  CheckCircle2,
  ChevronDown,
  Loader2,
  Play,
  Terminal,
} from "lucide-react";
import { useState } from "react";
import type { Health, Job } from "../lib/types";

interface RenderPanelProps {
  job: Job;
  health: Health | null;
  onRender: () => void;
}

const PIPELINE_STAGES = [
  "Detecting Variables",
  "Tracking Masks",
  "Rendering Pass",
  "Processing Audio",
  "Muxing Final MP4",
];

function stageMatches(chip: string, currentStage: string): boolean {
  return currentStage.toLowerCase().startsWith(chip.toLowerCase());
}

export function RenderPanel({ job, health, onRender }: RenderPanelProps) {
  const [showLogs, setShowLogs] = useState(false);

  const busy = job.status === "discovering" || job.status === "rendering";
  const modifiedCount = job.variables.filter(
    (v) => v.edit.action !== "keep"
  ).length;

  const currentIdx = PIPELINE_STAGES.findIndex((s) =>
    stageMatches(s, job.stage)
  );

  const modeLabel =
    health?.config.dry_run
      ? "Dry-Run FFmpeg"
      : health?.config.mode === "free_local"
      ? "Free Local (ComfyUI Wan 2.2)"
      : health?.config.mode === "optimal_cloud"
      ? "Optimal Cloud (fal.ai / Runway)"
      : "Hybrid Auto";

  return (
    <section
      id="render-queue-panel"
      className="studio-surface rounded-xl p-4 space-y-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-display text-sm font-semibold tracking-tight text-studio-text">
            Render Queue
          </h2>
          <p className="text-[11px] text-studio-dim">
            {modifiedCount} modified variable{modifiedCount === 1 ? "" : "s"} ·{" "}
            {modeLabel}
          </p>
        </div>

        <button
          id="render-video-btn"
          type="button"
          disabled={busy}
          onClick={onRender}
          className="inline-flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-studio-bg shadow-sm transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-55"
        >
          {busy ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Play className="h-4 w-4 fill-current" />
          )}
          {job.status === "discovering"
            ? "Discovering..."
            : job.status === "rendering"
            ? "Rendering..."
            : job.output_url
            ? "Re-Render Video"
            : "Render Video"}
        </button>
      </div>

      {/* Progress Bar */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-studio-text">
            {job.status === "done" ? (
              <span className="inline-flex items-center gap-1.5 text-emerald-400">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {job.stage}
              </span>
            ) : (
              job.stage
            )}
          </span>
          <span className="font-mono text-[11px] text-studio-muted">
            {job.progress}%
          </span>
        </div>

        <div className="relative h-2 w-full overflow-hidden rounded-full bg-studio-inset">
          <div
            style={{ width: `${job.progress}%` }}
            className={`relative h-full rounded-full transition-all duration-300 ${
              job.status === "error"
                ? "bg-red-500"
                : job.status === "done"
                ? "bg-emerald-500"
                : "bg-accent"
            } ${busy ? "progress-shimmer" : ""}`}
          />
        </div>

        {job.message && (
          <p className="text-[11px] text-studio-muted">{job.message}</p>
        )}
      </div>

      {/* Stage Pipeline Chips */}
      <div className="flex flex-wrap gap-1.5">
        {PIPELINE_STAGES.map((stage, idx) => {
          const isCurrent = stageMatches(stage, job.stage);
          const isCompleted =
            job.status === "done" ||
            (job.status === "ready" && idx <= 1) ||
            (currentIdx !== -1 && idx < currentIdx);

          return (
            <span
              key={stage}
              className={`rounded-md border px-2 py-0.5 font-mono text-[10px] transition ${
                isCurrent
                  ? "border-accent/60 bg-accent/15 text-accent-hover"
                  : isCompleted
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-studio-border bg-studio-inset text-studio-dim"
              }`}
            >
              {stage}
            </span>
          );
        })}
      </div>

      {/* Collapsible Worker Log Tail */}
      {job.log.length > 0 && (
        <div className="border-t border-studio-border/60 pt-2">
          <button
            type="button"
            onClick={() => setShowLogs((s) => !s)}
            className="flex w-full items-center justify-between text-[11px] text-studio-dim hover:text-studio-muted"
          >
            <span className="inline-flex items-center gap-1.5">
              <Terminal className="h-3 w-3" />
              Worker Activity ({job.log.length})
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${
                showLogs ? "rotate-180" : ""
              }`}
            />
          </button>

          {showLogs && (
            <pre className="studio-inset mt-2 max-h-32 overflow-y-auto rounded-lg p-2.5 font-mono text-[10px] leading-relaxed text-studio-muted">
              {job.log.slice(-20).join("\n")}
            </pre>
          )}
        </div>
      )}
    </section>
  );
}
