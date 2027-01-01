"use client";

import { AudioWaveform, Loader2, Mic, Music2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import type { RenderAudioSettings, ReverbPreset } from "../lib/types";
import { Section, Segmented, Slider, Switch } from "./ui/Controls";

interface AudioStudioProps {
  hasSourceAudio: boolean;
  settings: RenderAudioSettings;
  transcribing: boolean;
  onChange: (next: RenderAudioSettings) => void;
  onTranscribe: () => void;
  onUploadMusicLayer: (file: File) => void;
}

const VOICE_OPTIONS = [
  { value: "af_heart", label: "Kokoro-82M · Heart (US F)" },
  { value: "am_adam", label: "Kokoro-82M · Adam (US M)" },
  { value: "bf_emma", label: "Kokoro-82M · Emma (UK F)" },
  { value: "qwen3_clone", label: "Kokoro-82M · Source Pitch Clone" },
  { value: "elevenlabs_rachel", label: "ElevenLabs · Rachel (TTS)" },
  { value: "elevenlabs_adam", label: "ElevenLabs · Adam (TTS)" },
  { value: "elevenlabs_bella", label: "ElevenLabs · Bella (TTS)" },
  { value: "elevenlabs_sts_rachel", label: "ElevenLabs · Voice Changer (Rachel STS)" },
  { value: "elevenlabs_sts_adam", label: "ElevenLabs · Voice Changer (Adam STS)" },
];

export function AudioStudio({
  hasSourceAudio,
  settings,
  transcribing,
  onChange,
  onTranscribe,
  onUploadMusicLayer,
}: AudioStudioProps) {
  const [open, setOpen] = useState(false);
  const musicInputRef = useRef<HTMLInputElement | null>(null);

  return (
    <Section
      id="audio-studio-section"
      title="Audio Studio"
      subtitle={
        settings.mode === "keep"
          ? hasSourceAudio
            ? "Keep Original Audio"
            : "No source audio"
          : "Modify Audio · Demucs + TTS + FFmpeg Mix"
      }
      icon={<AudioWaveform className="h-4 w-4" />}
      open={open}
      onToggle={() => setOpen((o) => !o)}
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-medium text-studio-muted">
            Audio Mode
          </span>
          <Segmented<"keep" | "modify">
            id="audio-mode-toggle"
            size="sm"
            value={settings.mode}
            options={[
              { value: "keep", label: "Keep Original Audio" },
              { value: "modify", label: "Modify Audio" },
            ]}
            onChange={(mode) => onChange({ ...settings, mode })}
          />
        </div>

        {settings.mode === "modify" && (
          <div className="space-y-4 border-t border-studio-border/60 pt-3">
            <Switch
              id="demucs-stems-switch"
              checked={settings.separate_stems}
              onChange={(separate_stems) =>
                onChange({ ...settings, separate_stems })
              }
              label="Demucs Stem Separation (htdemucs)"
              hint="Splits Dialogue/Vocals from Background/SFX before re-mixing"
            />

            {/* Dialogue Transcription & Script Editing */}
            <div className="space-y-2 rounded-lg border border-studio-border bg-studio-inset p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-xs font-medium text-studio-text">
                  <Mic className="h-3.5 w-3.5 text-accent" />
                  Dialogue Script (faster-whisper)
                </span>
                <button
                  id="transcribe-btn"
                  type="button"
                  disabled={transcribing}
                  onClick={onTranscribe}
                  className="inline-flex items-center gap-1.5 rounded-md border border-studio-borderStrong bg-studio-elevated px-2.5 py-1 text-[11px] font-medium text-studio-text transition hover:border-accent/60 disabled:opacity-50"
                >
                  {transcribing && (
                    <Loader2 className="h-3 w-3 animate-spin text-accent" />
                  )}
                  {transcribing ? "Transcribing..." : "Auto-Transcribe"}
                </button>
              </div>

              {settings.segments.length > 0 && (
                <div className="max-h-28 space-y-1.5 overflow-y-auto pr-1">
                  {settings.segments.map((seg, idx) => (
                    <div
                      key={`${seg.start}-${idx}`}
                      className="flex items-center gap-2 text-[11px]"
                    >
                      <span className="w-20 shrink-0 font-mono text-[10px] text-studio-dim">
                        {seg.start.toFixed(1)}–{seg.end.toFixed(1)}s
                      </span>
                      <input
                        type="text"
                        value={seg.text}
                        onChange={(e) => {
                          const nextSegs = settings.segments.map((s, i) =>
                            i === idx ? { ...s, text: e.target.value } : s
                          );
                          onChange({
                            ...settings,
                            segments: nextSegs,
                            edited_script: nextSegs
                              .map((s) => s.text)
                              .join(" "),
                          });
                        }}
                        className="flex-1 rounded border border-studio-border bg-studio-panel px-2 py-1 text-xs text-studio-text outline-none focus:border-accent"
                      />
                    </div>
                  ))}
                </div>
              )}

              <textarea
                id="edited-script-textarea"
                rows={2}
                value={settings.edited_script}
                placeholder="Edit or write new spoken dialogue to regenerate voice..."
                onChange={(e) =>
                  onChange({ ...settings, edited_script: e.target.value })
                }
                className="w-full resize-none rounded-lg border border-studio-border bg-studio-panel px-2.5 py-2 text-xs text-studio-text placeholder:text-studio-dim outline-none focus:border-accent"
              />

              <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
                <label
                  htmlFor="voice-select"
                  className="text-[11px] text-studio-muted"
                >
                  Synthesis Voice (Kokoro-82M / Pitch Clone / ElevenLabs STS)
                </label>
                <select
                  id="voice-select"
                  value={settings.voice}
                  onChange={(e) =>
                    onChange({ ...settings, voice: e.target.value })
                  }
                  className="rounded-lg border border-studio-border bg-studio-panel px-2.5 py-1.5 text-xs text-studio-text outline-none focus:border-accent"
                >
                  {VOICE_OPTIONS.map((v) => (
                    <option key={v.value} value={v.value}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {/* SFX / Music Layer Upload */}
            <div className="flex items-center justify-between gap-3 rounded-lg border border-studio-border bg-studio-inset p-3">
              <input
                ref={musicInputRef}
                type="file"
                accept="audio/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) onUploadMusicLayer(f);
                }}
              />
              <div className="min-w-0">
                <p className="inline-flex items-center gap-1.5 text-xs font-medium text-studio-text">
                  <Music2 className="h-3.5 w-3.5 text-accent" />
                  SFX / Music Bed Layer
                </p>
                <p className="truncate text-[11px] text-studio-dim">
                  {settings.music_layer_url
                    ? "Custom audio layer attached"
                    : "Optional WAV/MP3 overlay mixed via FFmpeg"}
                </p>
              </div>
              <button
                id="upload-music-layer-btn"
                type="button"
                onClick={() => musicInputRef.current?.click()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-studio-borderStrong bg-studio-elevated px-2.5 py-1.5 text-xs font-medium text-studio-text transition hover:border-accent/60"
              >
                <Upload className="h-3.5 w-3.5 text-accent" />
                {settings.music_layer_url ? "Replace" : "Upload Audio"}
              </button>
            </div>

            {/* Volume & FX Controls */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Slider
                id="dialogue-vol-slider"
                label="Dialogue Vol"
                value={settings.dialogue_volume}
                min={0}
                max={2}
                step={0.05}
                onChange={(dialogue_volume) =>
                  onChange({ ...settings, dialogue_volume })
                }
              />
              <Slider
                id="background-vol-slider"
                label="Background Vol"
                value={settings.background_volume}
                min={0}
                max={2}
                step={0.05}
                onChange={(background_volume) =>
                  onChange({ ...settings, background_volume })
                }
              />
              <Slider
                id="music-vol-slider"
                label="SFX / Music Vol"
                value={settings.music_volume}
                min={0}
                max={2}
                step={0.05}
                onChange={(music_volume) =>
                  onChange({ ...settings, music_volume })
                }
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Slider
                id="pitch-semitones-slider"
                label="Voice Pitch Shift"
                value={settings.pitch_semitones}
                min={-12}
                max={12}
                step={1}
                suffix=" st"
                onChange={(pitch_semitones) =>
                  onChange({ ...settings, pitch_semitones })
                }
              />

              <div className="space-y-1.5">
                <span className="block text-xs text-studio-muted">
                  Reverb Preset
                </span>
                <Segmented<ReverbPreset>
                  id="reverb-preset-select"
                  size="sm"
                  value={settings.reverb}
                  options={[
                    { value: "none", label: "None" },
                    { value: "room", label: "Room" },
                    { value: "hall", label: "Hall" },
                    { value: "cathedral", label: "Cathedral" },
                  ]}
                  onChange={(reverb) => onChange({ ...settings, reverb })}
                />
              </div>
            </div>
          </div>
        )}
      </div>
    </Section>
  );
}
