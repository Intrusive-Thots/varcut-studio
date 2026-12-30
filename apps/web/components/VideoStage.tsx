"use client";

import {
  Crosshair,
  Eye,
  Layers,
  Loader2,
  Pause,
  Play,
  Scan,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { fileUrl } from "../lib/api";
import type { Category, Job, Variable } from "../lib/types";
import { Segmented } from "./ui/Controls";

interface VideoStageProps {
  job: Job;
  selectedVarId: string | null;
  addingPoint: boolean;
  onSelectVar: (varId: string) => void;
  onAddPointVariable: (
    sec: number,
    x: number,
    y: number,
    label?: string,
    category?: Category
  ) => void;
}

type OverlayMode = "boxes" | "mask" | "off";

function formatTime(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const ms = Math.floor((sec % 1) * 10);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${ms}`;
}

export function VideoStage({
  job,
  selectedVarId,
  addingPoint,
  onSelectVar,
  onAddPointVariable,
}: VideoStageProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const maskVideoRef = useRef<HTMLVideoElement | null>(null);

  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(job.video.duration || 1);
  const [overlayMode, setOverlayMode] = useState<OverlayMode>("boxes");
  const [pointMode, setPointMode] = useState(false);
  const [ripple, setRipple] = useState<{ x: number; y: number; key: number } | null>(
    null
  );

  const selectedVar: Variable | undefined =
    job.variables.find((v) => v.id === selectedVarId) ?? job.variables[0];

  useEffect(() => {
    setDuration(job.video.duration || 1);
    setCurrentTime(0);
    setPlaying(false);
  }, [job.id, job.video.duration]);

  // Keep SAM 2.1 mask overlay video synced with main source video
  useEffect(() => {
    const main = videoRef.current;
    const mask = maskVideoRef.current;
    if (!main || !mask) return;
    if (Math.abs(mask.currentTime - main.currentTime) > 0.12) {
      mask.currentTime = main.currentTime;
    }
    if (playing && mask.paused) {
      void mask.play().catch(() => {});
    } else if (!playing && !mask.paused) {
      mask.pause();
    }
  }, [playing, currentTime, overlayMode, selectedVar?.overlay_url]);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      void v.play().catch(() => {});
      setPlaying(true);
    } else {
      v.pause();
      setPlaying(false);
    }
  };

  const seekTo = (sec: number) => {
    const clamped = Math.max(0, Math.min(duration, sec));
    setCurrentTime(clamped);
    if (videoRef.current) {
      videoRef.current.currentTime = clamped;
    }
    if (maskVideoRef.current) {
      maskVideoRef.current.currentTime = clamped;
    }
  };

  const handleStageClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!pointMode || addingPoint) return;
    const v = videoRef.current;
    if (!v) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const vw = v.videoWidth || job.video.width || rect.width;
    const vh = v.videoHeight || job.video.height || rect.height;
    const videoAspect = vw / vh;
    const rectAspect = rect.width / rect.height;

    let drawW = rect.width;
    let drawH = rect.height;
    let offX = 0;
    let offY = 0;
    if (rectAspect > videoAspect) {
      drawW = rect.height * videoAspect;
      offX = (rect.width - drawW) / 2;
    } else {
      drawH = rect.width / videoAspect;
      offY = (rect.height - drawH) / 2;
    }

    const relX = (e.clientX - rect.left - offX) / drawW;
    const relY = (e.clientY - rect.top - offY) / drawH;
    if (relX < 0 || relX > 1 || relY < 0 || relY > 1) return;

    setRipple({ x: relX * 100, y: relY * 100, key: Date.now() });
    setTimeout(() => setRipple(null), 900);
    setPointMode(false);
    onAddPointVariable(v.currentTime, Number(relX.toFixed(4)), Number(relY.toFixed(4)));
  };

  return (
    <div className="studio-surface rounded-xl overflow-hidden">
      {/* Stage Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-studio-border/70 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Segmented<OverlayMode>
            id="overlay-mode-toggle"
            size="sm"
            value={overlayMode}
            options={[
              { value: "boxes", label: "Boxes" },
              { value: "mask", label: "SAM Mask" },
              { value: "off", label: "Clean" },
            ]}
            onChange={setOverlayMode}
          />
          <button
            id="click-to-add-btn"
            type="button"
            onClick={() => setPointMode((p) => !p)}
            disabled={addingPoint}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              pointMode
                ? "border-accent bg-accent text-studio-bg"
                : "border-studio-borderStrong bg-studio-elevated text-studio-text hover:border-accent/60"
            }`}
          >
            {addingPoint ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Crosshair className="h-3.5 w-3.5" />
            )}
            {addingPoint
              ? "Tracking Point..."
              : pointMode
              ? "Click Frame to Track"
              : "Click-to-Add Variable"}
          </button>
        </div>

        <div className="flex items-center gap-2 font-mono text-[11px] text-studio-muted">
          <span className="inline-flex items-center gap-1">
            <Scan className="h-3 w-3 text-accent" />
            {job.video.width}×{job.video.height}
          </span>
          <span>·</span>
          <span>{job.video.fps} fps</span>
        </div>
      </div>

      {/* Video Canvas */}
      <div className="relative flex items-center justify-center bg-black/90 p-2 sm:p-3">
        <div
          onClick={handleStageClick}
          style={{
            aspectRatio: `${job.video.width || 16} / ${job.video.height || 9}`,
          }}
          className={`relative max-h-[470px] w-full overflow-hidden rounded-lg bg-black ${
            pointMode ? "cursor-crosshair ring-2 ring-accent/80" : ""
          }`}
        >
          <video
            ref={videoRef}
            src={fileUrl(job.video.url)}
            playsInline
            muted={false}
            onLoadedMetadata={(e) => {
              const d = e.currentTarget.duration;
              if (Number.isFinite(d) && d > 0) setDuration(d);
            }}
            onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
            onEnded={() => setPlaying(false)}
            className="h-full w-full object-contain"
          />

          {/* SAM 2.1 Mask Overlay Video */}
          {overlayMode === "mask" && selectedVar?.overlay_url && (
            <video
              ref={maskVideoRef}
              key={selectedVar.overlay_url}
              src={fileUrl(selectedVar.overlay_url)}
              playsInline
              muted
              className="pointer-events-none absolute inset-0 h-full w-full object-contain opacity-75"
            />
          )}

          {/* Bounding Box Overlays */}
          {overlayMode === "boxes" &&
            job.variables.map((v) => {
              const [ymin, xmin, ymax, xmax] = v.box_2d;
              const isSelected = v.id === selectedVar?.id;
              return (
                <button
                  key={v.id}
                  type="button"
                  onClick={(ev) => {
                    if (pointMode) return;
                    ev.stopPropagation();
                    onSelectVar(v.id);
                  }}
                  style={{
                    top: `${ymin / 10}%`,
                    left: `${xmin / 10}%`,
                    height: `${Math.max(2, (ymax - ymin) / 10)}%`,
                    width: `${Math.max(2, (xmax - xmin) / 10)}%`,
                    borderColor: v.color,
                    backgroundColor: isSelected
                      ? `${v.color}2e`
                      : `${v.color}16`,
                  }}
                  className={`absolute rounded-md border transition-all ${
                    pointMode ? "pointer-events-none" : "cursor-pointer"
                  } ${isSelected ? "border-2 shadow-sm" : "border opacity-85 hover:opacity-100"}`}
                >
                  <span
                    style={{ backgroundColor: v.color }}
                    className="absolute -top-5 left-0 inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold text-black shadow"
                  >
                    {`{{${v.id}}}`}
                    <span className="max-w-[90px] truncate font-sans font-medium">
                      {v.label}
                    </span>
                  </span>
                </button>
              );
            })}

          {/* Point-Prompt Click Ripple */}
          {ripple && (
            <span
              key={ripple.key}
              style={{ left: `${ripple.x}%`, top: `${ripple.y}%` }}
              className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2"
            >
              <span className="block h-9 w-9 animate-ping rounded-full bg-accent/60" />
              <span className="absolute left-1/2 top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-accent" />
            </span>
          )}

          {pointMode && (
            <div className="pointer-events-none absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full bg-black/80 px-3 py-1 text-xs font-medium text-accent ring-1 ring-accent/50">
              Click any subject or prop on this frame to track a new variable
            </div>
          )}
        </div>
      </div>

      {/* Transport Scrubber */}
      <div className="flex items-center gap-3 border-t border-studio-border/60 bg-studio-panel px-4 py-2.5">
        <button
          id="stage-play-btn"
          type="button"
          onClick={togglePlay}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-studio-borderStrong bg-studio-elevated text-studio-text transition hover:border-accent/70 hover:text-accent"
          aria-label={playing ? "Pause video" : "Play video"}
        >
          {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
        </button>

        <span className="shrink-0 whitespace-nowrap font-mono text-xs tabular-nums text-studio-muted">
          {formatTime(currentTime)}{" "}
          <span className="text-studio-dim">/ {formatTime(duration)}</span>
        </span>

        <input
          id="stage-scrubber"
          type="range"
          min={0}
          max={duration || 1}
          step={0.04}
          value={currentTime}
          onChange={(e) => seekTo(parseFloat(e.target.value))}
          className="studio-slider flex-1 cursor-pointer"
        />

        {selectedVar && (
          <span className="hidden items-center gap-1.5 rounded-md border border-studio-border bg-studio-inset px-2 py-1 text-[11px] text-studio-muted sm:inline-flex">
            {overlayMode === "mask" ? (
              <Layers className="h-3 w-3 text-accent" />
            ) : (
              <Eye className="h-3 w-3 text-accent" />
            )}
            <span className="font-mono">{`{{${selectedVar.id}}}`}</span>
          </span>
        )}
      </div>

      {/* 1 FPS Keyframe Filmstrip */}
      {job.keyframes.length > 0 && (
        <div className="border-t border-studio-border/60 bg-studio-inset px-3 py-2.5">
          <div className="mb-1.5 flex items-center justify-between text-[11px] text-studio-dim">
            <span>Keyframes (1 fps · click to seek)</span>
            <span>{job.keyframes.length} frames</span>
          </div>
          <div className="flex gap-2 overflow-x-auto pb-1">
            {job.keyframes.map((kf) => {
              const isNear = Math.abs(currentTime - kf.sec) < 0.65;
              return (
                <button
                  key={kf.index}
                  type="button"
                  onClick={() => seekTo(kf.sec)}
                  className={`group relative shrink-0 overflow-hidden rounded-md border transition ${
                    isNear
                      ? "border-accent ring-1 ring-accent/40"
                      : "border-studio-border hover:border-studio-borderStrong"
                  }`}
                >
                  <img
                    src={fileUrl(kf.url)}
                    alt={`Keyframe ${kf.sec}s`}
                    className="h-12 w-20 object-cover"
                  />
                  <span className="absolute bottom-0.5 right-0.5 rounded bg-black/75 px-1 font-mono text-[9px] text-studio-text">
                    {kf.sec}s
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
