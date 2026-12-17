export type RuntimeMode = "hybrid" | "free_local" | "optimal_cloud";
export type VisionProvider = "auto" | "local" | "cloud" | "mock";
export type VideoProvider = "auto" | "comfyui" | "fal" | "runway" | "mock";
export type AudioProvider = "auto" | "local" | "elevenlabs" | "mock";

export interface ProviderConfig {
  mode: RuntimeMode;
  vision: VisionProvider;
  video: VideoProvider;
  audio: AudioProvider;
  dry_run: boolean;
}

export interface Health {
  ok: boolean;
  version: string;
  ffmpeg: boolean;
  comfyui_online: boolean;
  gpu: string | null;
  keys: {
    fal: boolean;
    gemini: boolean;
    elevenlabs: boolean;
    runway: boolean;
    hf: boolean;
  };
  local_models: {
    torch: boolean;
    transformers: boolean;
    sam2: boolean;
    faster_whisper: boolean;
    demucs: boolean;
    kokoro: boolean;
  };
  config: ProviderConfig;
}

export type Category = "character" | "object" | "wardrobe" | "background";
export type ActionMode =
  | "keep"
  | "replace_prompt"
  | "replace_image"
  | "swap_texture"
  | "remove";

export interface VariableEdit {
  action: ActionMode;
  prompt: string;
  reference_image_url: string | null;
  reference_cutout_url: string | null;
  mask_strength: number;
  feather: number;
  color_match: number;
}

export interface Variable {
  id: string;
  label: string;
  category: Category;
  color: string;
  thumbnail_url: string | null;
  first_seen_sec: number;
  box_2d: [number, number, number, number];
  mask_url: string | null;
  overlay_url: string | null;
  source: "auto" | "point";
  edit: VariableEdit;
}

export interface VideoMeta {
  filename: string;
  url: string;
  width: number;
  height: number;
  fps: number;
  duration: number;
  has_audio: boolean;
}

export interface Keyframe {
  index: number;
  sec: number;
  url: string;
}

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
}

export type JobStatus =
  | "uploaded"
  | "discovering"
  | "ready"
  | "rendering"
  | "done"
  | "error";

export interface Job {
  id: string;
  created_at: string;
  status: JobStatus;
  stage: string;
  progress: number;
  message: string;
  log: string[];
  video: VideoMeta;
  keyframes: Keyframe[];
  audio_url: string | null;
  variables: Variable[];
  transcript: TranscriptSegment[];
  output_url: string | null;
  error: string | null;
}

export type Resolution = "480p" | "720p" | "1080p";
export type QualityPreset = "draft" | "balanced" | "high";
export type ReverbPreset = "none" | "room" | "hall" | "cathedral";

export interface RenderVideoSettings {
  resolution: Resolution;
  quality: QualityPreset;
  motion_strength: number;
  scene_prompt: string;
  seed: number;
  seed_locked: boolean;
}

export interface RenderAudioSettings {
  mode: "keep" | "modify";
  separate_stems: boolean;
  edited_script: string;
  segments: TranscriptSegment[];
  voice: string;
  music_layer_url: string | null;
  dialogue_volume: number;
  background_volume: number;
  music_volume: number;
  pitch_semitones: number;
  reverb: ReverbPreset;
}

export interface RenderRequest {
  video: RenderVideoSettings;
  audio: RenderAudioSettings;
  providers?: {
    video?: VideoProvider;
    audio?: AudioProvider;
  };
}
