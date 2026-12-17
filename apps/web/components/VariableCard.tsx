"use client";

import { Check, Copy, ImagePlus, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { fileUrl } from "../lib/api";
import type { ActionMode, Category, Variable, VariableEdit } from "../lib/types";
import { Slider } from "./ui/Controls";

interface VariableCardProps {
  variable: Variable;
  selected: boolean;
  onSelect: () => void;
  onUpdate: (patch: {
    label?: string;
    category?: Category;
    edit?: Partial<VariableEdit>;
  }) => void;
  onDelete: () => void;
  onUploadReference: (file: File) => void;
}

const ACTION_OPTIONS: { value: ActionMode; label: string }[] = [
  { value: "keep", label: "Keep Original" },
  { value: "replace_prompt", label: "Replace with Prompt" },
  { value: "replace_image", label: "Replace with Image" },
  { value: "swap_texture", label: "Swap Outfit / Texture" },
  { value: "remove", label: "Remove Object" },
];

const CATEGORY_OPTIONS: { value: Category; label: string }[] = [
  { value: "character", label: "Character" },
  { value: "object", label: "Object / Prop" },
  { value: "wardrobe", label: "Wardrobe" },
  { value: "background", label: "Background" },
];

export function VariableCard({
  variable,
  selected,
  onSelect,
  onUpdate,
  onDelete,
  onUploadReference,
}: VariableCardProps) {
  const [copied, setCopied] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const token = `{{${variable.id}}}`;

  const copyToken = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(token);
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      // clipboard blocked
    }
  };

  const needsPrompt =
    variable.edit.action === "replace_prompt" ||
    variable.edit.action === "swap_texture" ||
    variable.edit.action === "replace_image";
  const needsReference =
    variable.edit.action === "replace_image" ||
    variable.edit.action === "swap_texture";
  const isModified = variable.edit.action !== "keep";

  return (
    <article
      onClick={onSelect}
      className={`rounded-xl border p-3.5 transition-all ${
        selected
          ? "border-studio-borderStrong bg-studio-elevated/90 shadow-md"
          : "border-studio-border bg-studio-panel hover:border-studio-borderStrong"
      }`}
    >
      {/* Top Row */}
      <div className="flex items-start gap-3">
        <div
          style={{ borderColor: variable.color }}
          className="relative h-14 w-14 shrink-0 overflow-hidden rounded-lg border-2 bg-studio-inset"
        >
          {variable.thumbnail_url ? (
            <img
              src={fileUrl(variable.thumbnail_url)}
              alt={variable.label}
              className="h-full w-full object-cover"
            />
          ) : (
            <div className="flex h-full w-full items-center justify-center font-mono text-[10px] text-studio-dim">
              {variable.id}
            </div>
          )}
          <span
            style={{ backgroundColor: variable.color }}
            className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-tl"
          />
        </div>

        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={copyToken}
              title="Copy variable token"
              className="inline-flex items-center gap-1 rounded border border-studio-borderStrong bg-studio-inset px-1.5 py-0.5 font-mono text-[11px] font-medium text-accent transition hover:border-accent/60"
            >
              {token}
              {copied ? (
                <Check className="h-3 w-3 text-emerald-400" />
              ) : (
                <Copy className="h-3 w-3 text-studio-dim" />
              )}
            </button>

            <select
              aria-label={`Category for ${variable.label}`}
              value={variable.category}
              onChange={(e) =>
                onUpdate({ category: e.target.value as Category })
              }
              className="rounded border border-studio-border bg-studio-inset px-1.5 py-0.5 text-[11px] text-studio-muted outline-none focus:border-accent"
            >
              {CATEGORY_OPTIONS.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>

            <span className="ml-auto font-mono text-[10px] text-studio-dim">
              @{variable.first_seen_sec.toFixed(1)}s
            </span>

            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onDelete();
              }}
              aria-label={`Delete ${variable.label}`}
              className="rounded p-1 text-studio-dim transition hover:bg-red-500/10 hover:text-red-400"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>

          <input
            type="text"
            value={variable.label}
            aria-label={`Variable label for ${variable.id}`}
            onChange={(e) => onUpdate({ label: e.target.value })}
            className="w-full rounded-md border border-transparent bg-transparent px-1.5 py-0.5 text-sm font-semibold text-studio-text outline-none transition hover:border-studio-border focus:border-accent focus:bg-studio-inset"
          />
        </div>
      </div>

      {/* Action Mode */}
      <div className="mt-3 space-y-2.5">
        <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
          <label
            htmlFor={`action-${variable.id}`}
            className="text-xs font-medium text-studio-muted"
          >
            Action Mode
          </label>
          <select
            id={`action-${variable.id}`}
            value={variable.edit.action}
            onChange={(e) =>
              onUpdate({ edit: { action: e.target.value as ActionMode } })
            }
            className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium outline-none transition ${
              isModified
                ? "border-accent/60 bg-accent/10 text-accent-hover"
                : "border-studio-border bg-studio-inset text-studio-text"
            }`}
          >
            {ACTION_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value} className="bg-studio-panel text-studio-text">
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        {/* Target Prompt */}
        {needsPrompt && (
          <div>
            <label
              htmlFor={`prompt-${variable.id}`}
              className="mb-1 block text-[11px] text-studio-muted"
            >
              Target Prompt
            </label>
            <textarea
              id={`prompt-${variable.id}`}
              rows={2}
              value={variable.edit.prompt}
              placeholder={
                variable.edit.action === "swap_texture"
                  ? "e.g., crimson silk velvet trench coat with gold embroidery"
                  : "e.g., armored cybernetic samurai, cinematic rim light"
              }
              onChange={(e) => onUpdate({ edit: { prompt: e.target.value } })}
              className="w-full resize-none rounded-lg border border-studio-border bg-studio-inset px-2.5 py-2 text-xs text-studio-text placeholder:text-studio-dim outline-none focus:border-accent"
            />
          </div>
        )}

        {/* Reference Image Upload + Cutout Preview */}
        {needsReference && (
          <div className="flex items-center gap-3 rounded-lg border border-studio-border bg-studio-inset p-2.5">
            <input
              ref={fileRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) onUploadReference(f);
              }}
            />
            {variable.edit.reference_cutout_url ? (
              <img
                src={fileUrl(variable.edit.reference_cutout_url)}
                alt="Background-removed cutout"
                className="bg-checkerboard h-14 w-14 shrink-0 rounded-md border border-studio-borderStrong object-contain"
              />
            ) : (
              <div className="bg-checkerboard flex h-14 w-14 shrink-0 items-center justify-center rounded-md border border-dashed border-studio-borderStrong text-studio-dim">
                <ImagePlus className="h-5 w-5" />
              </div>
            )}

            <div className="min-w-0 flex-1">
              <p className="text-xs font-medium text-studio-text">
                {variable.edit.reference_cutout_url
                  ? "Cutout ready (auto background-removed)"
                  : "Upload reference PNG/JPG"}
              </p>
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="mt-1 inline-flex items-center gap-1 rounded-md border border-studio-borderStrong bg-studio-elevated px-2.5 py-1 text-[11px] font-medium text-studio-text transition hover:border-accent/60"
              >
                <ImagePlus className="h-3 w-3 text-accent" />
                {variable.edit.reference_cutout_url
                  ? "Replace Reference"
                  : "Choose Image"}
              </button>
            </div>
          </div>
        )}

        {/* Mask Blending Sliders */}
        {isModified && (
          <div className="grid grid-cols-1 gap-2.5 rounded-lg border border-studio-border/60 bg-studio-inset/70 p-2.5 sm:grid-cols-3">
            <Slider
              id={`strength-${variable.id}`}
              label="Mask Strength"
              value={variable.edit.mask_strength}
              min={0}
              max={1}
              step={0.05}
              onChange={(v) => onUpdate({ edit: { mask_strength: v } })}
            />
            <Slider
              id={`feather-${variable.id}`}
              label="Feathering"
              value={variable.edit.feather}
              min={0}
              max={50}
              step={1}
              suffix="px"
              onChange={(v) => onUpdate({ edit: { feather: v } })}
            />
            <Slider
              id={`colormatch-${variable.id}`}
              label="Color-Match"
              value={variable.edit.color_match}
              min={0}
              max={1}
              step={0.05}
              onChange={(v) => onUpdate({ edit: { color_match: v } })}
            />
          </div>
        )}
      </div>
    </article>
  );
}
