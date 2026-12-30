"use client";

import { Download, MoveHorizontal, Pause, Play, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { fileUrl } from "../lib/api";
import type { Job } from "../lib/types";

interface BeforeAfterPlayerProps {
  job: Job;
  splitPct?: number;
  onSplitChange?: (pct: number) => void;
}

export function BeforeAfterPlayer({
  job,
  splitPct: controlledSplit,
  onSplitChange,
}: BeforeAfterPlayerProps) {
  const beforeRef = useRef<HTMLVideoElement | null>(null);
  const afterRef = useRef<HTMLVideoElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const [internalSplit, setInternalSplit] = useState(50);
  const splitPct = controlledSplit ?? internalSplit;
  const setSplitPct = (val: number) => {
    if (onSplitChange) onSplitChange(val);
    else setInternalSplit(val);
  };
  const [dragging, setDragging] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(job.video.duration || 1);

  const outputSrc = fileUrl(job.output_url);
  const sourceSrc = fileUrl(job.video.url);

  useEffect(() => {
    const b = beforeRef.current;
    const a = afterRef.current;
    if (!b || !a) return;
    if (Math.abs(a.currentTime - b.currentTime) > 0.1) {
      a.currentTime = b.currentTime;
    }
  }, [currentTime]);

  const togglePlay = () => {
    const b = beforeRef.current;
    const a = afterRef.current;
    if (!b || !a) return;
    if (b.paused) {
      a.currentTime = b.currentTime;
      void b.play().catch(() => {});
      void a.play().catch(() => {});
      setPlaying(true);
    } else {
      b.pause();
      a.pause();
      setPlaying(false);
    }
  };

  const seekBoth = (sec: number) => {
    const clamped = Math.max(0, Math.min(duration, sec));
    setCurrentTime(clamped);
    if (beforeRef.current) beforeRef.current.currentTime = clamped;
    if (afterRef.current) afterRef.current.currentTime = clamped;
  };

  const updateSplitFromClientX = (clientX: number) => {
    const el = containerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const pct = ((clientX - rect.left) / rect.width) * 100;
    setSplitPct(Math.max(2, Math.min(98, pct)));
  };

  return (
    <div className="studio-surface rounded-xl overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-studio-border/70 px-4 py-2.5">
        <div className="flex items-center gap-2 text-xs text-studio-muted">
          <MoveHorizontal className="h-4 w-4 text-accent" />
          <span>Drag divider or use arrow keys to compare Before / After</span>
        </div>

        {outputSrc && (
          <a
            id="download-output-mp4"
            href={outputSrc}
            download={`varcut_${job.id}.mp4`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-studio-bg transition hover:bg-accent-hover"
          >
            <Download className="h-3.5 w-3.5" />
            Download MP4
          </a>
        )}
      </div>

      <div className="bg-black/90 p-2 sm:p-3">
        <div
          ref={containerRef}
          style={{
            aspectRatio: `${job.video.width || 16} / ${job.video.height || 9}`,
          }}
          onPointerMove={(e) => {
            if (dragging) updateSplitFromClientX(e.clientX);
          }}
          onPointerUp={() => setDragging(false)}
          onPointerLeave={() => setDragging(false)}
          className="relative max-h-[470px] w-full select-none overflow-hidden rounded-lg bg-black"
        >
          {/* BEFORE video (original, muted during compare so rendered audio dominates) */}
          <video
            ref={beforeRef}
            src={sourceSrc}
            playsInline
            muted
            loop
            onLoadedMetadata={(e) => {
              const d = e.currentTarget.duration;
              if (Number.isFinite(d) && d > 0) setDuration(d);
            }}
            onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
            className="h-full w-full object-contain"
          />

          {/* AFTER video clipped by splitPct */}
          <video
            ref={afterRef}
            src={outputSrc}
            playsInline
            loop
            style={{ clipPath: `inset(0 0 0 ${splitPct}%)` }}
            className="pointer-events-none absolute inset-0 h-full w-full object-contain"
          />

          {/* Labels */}
          <span className="pointer-events-none absolute left-3 top-3 rounded-md border border-white/15 bg-black/70 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-studio-muted">
            Before
          </span>
          <span className="pointer-events-none absolute right-3 top-3 rounded-md border border-accent/40 bg-black/75 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-accent">
            After
          </span>

          {/* Split Divider Handle */}
          <div
            role="slider"
            tabIndex={0}
            aria-label="Before and after split position"
            aria-valuemin={2}
            aria-valuemax={98}
            aria-valuenow={Math.round(splitPct)}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              setDragging(true);
              updateSplitFromClientX(e.clientX);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") setSplitPct(Math.max(2, splitPct - 4));
              if (e.key === "ArrowRight") setSplitPct(Math.min(98, splitPct + 4));
            }}
            style={{ left: `${splitPct}%` }}
            className="absolute inset-y-0 z-10 w-6 -translate-x-1/2 cursor-ew-resize outline-none"
          >
            <div className="mx-auto h-full w-0.5 bg-white/85 shadow" />
            <div className="absolute left-1/2 top-1/2 flex h-8 w-8 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-white/30 bg-studio-bg/95 text-accent shadow-lg">
              <MoveHorizontal className="h-4 w-4" />
            </div>
          </div>
        </div>
      </div>

      {/* Shared Transport */}
      <div className="flex items-center gap-3 border-t border-studio-border/60 bg-studio-panel px-4 py-2.5">
        <button
          id="compare-play-btn"
          type="button"
          onClick={togglePlay}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-studio-borderStrong bg-studio-elevated text-studio-text transition hover:border-accent/70 hover:text-accent"
        >
          {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
        </button>

        <button
          type="button"
          onClick={() => seekBoth(0)}
          title="Restart comparison"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-studio-border bg-studio-inset text-studio-muted transition hover:text-studio-text"
        >
          <RotateCcw className="h-3.5 w-3.5" />
        </button>

        <span className="w-20 shrink-0 font-mono text-xs text-studio-muted">
          {currentTime.toFixed(1)}s / {duration.toFixed(1)}s
        </span>

        <input
          id="compare-scrubber"
          type="range"
          min={0}
          max={duration || 1}
          step={0.04}
          value={currentTime}
          onChange={(e) => seekBoth(parseFloat(e.target.value))}
          className="studio-slider flex-1 cursor-pointer"
        />
      </div>
    </div>
  );
}
