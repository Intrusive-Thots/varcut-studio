"use client";

import { Clapperboard, Loader2, Sparkles, UploadCloud } from "lucide-react";
import { useRef, useState } from "react";

interface UploadZoneProps {
  uploading: boolean;
  workerOnline: boolean;
  onUpload: (file: File) => void;
  onLoadSample: () => void;
}

export function UploadZone({
  uploading,
  workerOnline,
  onUpload,
  onLoadSample,
}: UploadZoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const handleFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    onUpload(files[0]);
  };

  return (
    <div className="mx-auto my-8 max-w-3xl px-4">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleFiles(e.dataTransfer.files);
        }}
        className={`studio-surface relative flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-16 text-center transition-all ${
          dragging
            ? "border-accent bg-accent/5"
            : "border-studio-borderStrong hover:border-studio-muted/60"
        }`}
      >
        <input
          ref={inputRef}
          id="video-file-input"
          type="file"
          disabled={uploading || !workerOnline}
          accept="video/mp4,video/quicktime,video/webm,video/x-matroska,.mp4,.mov,.webm,.mkv,.m4v"
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />

        <div className="mb-5 flex h-14 w-14 items-center justify-center rounded-2xl border border-studio-borderStrong bg-studio-elevated text-accent shadow-lg">
          {uploading ? (
            <Loader2 className="h-7 w-7 animate-spin" />
          ) : (
            <UploadCloud className="h-7 w-7" />
          )}
        </div>

        <h2 className="font-display text-xl font-semibold tracking-tight text-studio-text">
          {uploading
            ? "Ingesting video & extracting keyframes…"
            : "Drop a video clip to extract editable variables"}
        </h2>
        <p className="mt-2 max-w-md text-sm text-studio-muted">
          Supports MP4, MOV, WebM, MKV, and M4V (max 30s recommended). VarCut
          discovers characters, outfits, props, and scenes, then tracks SAM 2.1
          masks frame-by-frame.
        </p>

        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <button
            id="upload-browse-btn"
            type="button"
            disabled={uploading || !workerOnline}
            onClick={() => inputRef.current?.click()}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-studio-bg shadow-sm transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-studio-elevated disabled:text-studio-dim disabled:opacity-60"
          >
            <Clapperboard className="h-4 w-4" />
            Choose Video File
          </button>

          <button
            id="load-sample-btn"
            type="button"
            disabled={uploading || !workerOnline}
            onClick={onLoadSample}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-studio-borderStrong bg-studio-elevated px-4 py-2.5 text-sm font-medium text-studio-text transition hover:border-accent/60 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4 text-accent" />
            Try Built-in 4s Demo Clip
          </button>
        </div>

        <div className="mt-8 grid w-full max-w-xl grid-cols-1 gap-2.5 text-left sm:grid-cols-3">
          <FeatureNote
            title="Auto Discovery"
            desc="Gemini 2.5 Flash or local Qwen2.5-VL finds {{var_1}}…{{var_n}}"
          />
          <FeatureNote
            title="SAM 2.1 Tracking"
            desc="Click any frame to add missed objects with point prompts"
          />
          <FeatureNote
            title="Hybrid Render"
            desc="ComfyUI Wan 2.2 VACE/Animate or fal.ai Kling O1 + Audio Studio"
          />
        </div>
      </div>
    </div>
  );
}

function FeatureNote({ title, desc }: { title: string; desc: string }) {
  return (
    <div className="studio-inset rounded-xl p-3">
      <p className="text-xs font-semibold text-studio-text">{title}</p>
      <p className="mt-0.5 text-[11px] leading-relaxed text-studio-dim">{desc}</p>
    </div>
  );
}
