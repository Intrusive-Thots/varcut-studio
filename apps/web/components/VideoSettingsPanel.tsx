"use client";

import { Dices, Lock, SlidersHorizontal, Unlock } from "lucide-react";
import { useState } from "react";
import type { QualityPreset, RenderVideoSettings, Resolution } from "../lib/types";
import { Section, Segmented, Slider } from "./ui/Controls";

interface VideoSettingsPanelProps {
  settings: RenderVideoSettings;
  onChange: (next: RenderVideoSettings) => void;
}

export function VideoSettingsPanel({
  settings,
  onChange,
}: VideoSettingsPanelProps) {
  const [open, setOpen] = useState(true);

  return (
    <Section
      id="video-settings-section"
      title="Video Settings"
      subtitle={`${settings.resolution} · ${settings.quality} · motion ${settings.motion_strength.toFixed(
        2
      )}`}
      icon={<SlidersHorizontal className="h-4 w-4" />}
      open={open}
      onToggle={() => setOpen((o) => !o)}
    >
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <span className="block text-xs text-studio-muted">Resolution</span>
            <Segmented<Resolution>
              id="resolution-select"
              size="sm"
              value={settings.resolution}
              options={[
                { value: "480p", label: "480p" },
                { value: "720p", label: "720p" },
                { value: "1080p", label: "1080p" },
              ]}
              onChange={(resolution) => onChange({ ...settings, resolution })}
            />
          </div>

          <div className="space-y-1.5">
            <span className="block text-xs text-studio-muted">
              Inference Quality
            </span>
            <Segmented<QualityPreset>
              id="quality-select"
              size="sm"
              value={settings.quality}
              options={[
                { value: "draft", label: "Draft" },
                { value: "balanced", label: "Balanced" },
                { value: "high", label: "High" },
              ]}
              onChange={(quality) => onChange({ ...settings, quality })}
            />
          </div>
        </div>

        <Slider
          id="motion-strength-slider"
          label="Motion Preservation Strength"
          value={settings.motion_strength}
          min={0.1}
          max={1.0}
          step={0.05}
          onChange={(motion_strength) =>
            onChange({ ...settings, motion_strength })
          }
        />

        <div>
          <label
            htmlFor="scene-restyle-prompt"
            className="mb-1.5 block text-xs text-studio-muted"
          >
            Lighting / Environment Restyle (optional global scene edit)
          </label>
          <input
            id="scene-restyle-prompt"
            type="text"
            value={settings.scene_prompt}
            placeholder="e.g., golden hour volumetric haze, wet cyberpunk neon reflections"
            onChange={(e) =>
              onChange({ ...settings, scene_prompt: e.target.value })
            }
            className="w-full rounded-lg border border-studio-border bg-studio-inset px-3 py-2 text-xs text-studio-text placeholder:text-studio-dim outline-none focus:border-accent"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-1 items-center gap-2 rounded-lg border border-studio-border bg-studio-inset px-2.5 py-1.5">
            <label htmlFor="seed-input" className="text-xs text-studio-muted">
              Seed
            </label>
            <input
              id="seed-input"
              type="number"
              value={settings.seed}
              onChange={(e) =>
                onChange({
                  ...settings,
                  seed: parseInt(e.target.value, 10) || 0,
                })
              }
              className="w-full bg-transparent font-mono text-xs text-studio-text outline-none"
            />
          </div>

          <button
            id="seed-lock-btn"
            type="button"
            onClick={() =>
              onChange({ ...settings, seed_locked: !settings.seed_locked })
            }
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
              settings.seed_locked
                ? "border-accent/60 bg-accent/10 text-accent"
                : "border-studio-border bg-studio-elevated text-studio-muted"
            }`}
          >
            {settings.seed_locked ? (
              <Lock className="h-3.5 w-3.5" />
            ) : (
              <Unlock className="h-3.5 w-3.5" />
            )}
            {settings.seed_locked ? "Locked" : "Random"}
          </button>

          <button
            id="seed-randomize-btn"
            type="button"
            onClick={() =>
              onChange({
                ...settings,
                seed: Math.floor(100000 + Math.random() * 899999),
              })
            }
            title="Roll new seed"
            className="inline-flex items-center gap-1 rounded-lg border border-studio-borderStrong bg-studio-elevated px-2.5 py-1.5 text-xs text-studio-text transition hover:border-accent/60"
          >
            <Dices className="h-3.5 w-3.5 text-accent" />
          </button>
        </div>
      </div>
    </Section>
  );
}
