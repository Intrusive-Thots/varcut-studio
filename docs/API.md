# VarCut Studio — Worker API Contract

Base URL: `http://localhost:8000` (the web client defaults to the same-origin Next.js proxy `/worker`, configurable via `NEXT_PUBLIC_WORKER_URL` and `WORKER_INTERNAL_URL`).
All JSON is **snake_case**. All `*_url` fields are worker-relative paths (e.g. `/files/jobs/<id>/source.mp4`);
the web client prefixes them with the worker base URL.

## Coordinates
* `box_2d` = `[ymin, xmin, ymax, xmax]` normalized to **0–1000** (Gemini convention).
* Click points (`x`, `y`) are normalized **0–1** relative to the displayed video frame.

## Endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/health` | – | `Health` |
| GET | `/config` | – | `ProviderConfig` |
| PUT | `/config` | `Partial<ProviderConfig>` | `ProviderConfig` |
| POST | `/jobs/upload` | multipart `file` | `Job` |
| POST | `/jobs/sample` | – | `Job` (generated 4s demo clip) |
| GET | `/jobs` | – | `Job[]` (most recent first) |
| GET | `/jobs/{id}` | – | `Job` |
| POST | `/jobs/{id}/discover` | `{ provider?: VisionProvider }` | `Job` (status → `discovering`, runs async) |
| POST | `/jobs/{id}/add-point-variable` | `{ sec, x, y, label?, category? }` | `Variable` |
| PATCH | `/jobs/{id}/variables/{var_id}` | `{ label?, category?, edit?: Partial<VariableEdit> }` | `Variable` |
| DELETE | `/jobs/{id}/variables/{var_id}` | – | `{ ok: true }` |
| POST | `/jobs/{id}/variables/{var_id}/reference` | multipart `file` | `Variable` (edit.reference_image_url + edit.reference_cutout_url set) |
| POST | `/jobs/{id}/audio/transcribe` | – | `{ segments: TranscriptSegment[] }` |
| POST | `/jobs/{id}/audio/layer` | multipart `file` | `{ url }` |
| POST | `/jobs/{id}/render` | `RenderRequest` | `Job` (status → `rendering`, runs async) |
| GET | `/jobs/{id}/status` | – | **SSE** stream: `data: <Job JSON>\n\n` on each change; closes after `ready`/`done`/`error` |
| GET | `/jobs/{id}/status?poll=1` | – | `Job` JSON (polling fallback) |
| GET | `/files/{path}` | – | static file from the data directory |

## Types (TypeScript notation)

```ts
type VisionProvider = "auto" | "local" | "cloud" | "mock";
type VideoProvider  = "auto" | "comfyui" | "fal" | "runway" | "mock";
type AudioProvider  = "auto" | "local" | "elevenlabs" | "mock";

interface ProviderConfig { mode: "hybrid" | "free_local" | "optimal_cloud"; vision: VisionProvider; video: VideoProvider; audio: AudioProvider; dry_run: boolean; }

interface Health {
  ok: boolean; version: string; ffmpeg: boolean; comfyui_online: boolean; gpu: string | null;
  keys: { fal: boolean; gemini: boolean; elevenlabs: boolean; runway: boolean; hf: boolean };
  local_models: { torch: boolean; transformers: boolean; sam2: boolean; faster_whisper: boolean; demucs: boolean; kokoro: boolean };
  config: ProviderConfig;
}

type Category = "character" | "object" | "wardrobe" | "background";
type ActionMode = "keep" | "replace_prompt" | "replace_image" | "swap_texture" | "remove";

interface VariableEdit {
  action: ActionMode; prompt: string;
  reference_image_url: string | null; reference_cutout_url: string | null;
  mask_strength: number;   // 0..1
  feather: number;         // 0..50 px
  color_match: number;     // 0..1
}

interface Variable {
  id: string; label: string; category: Category; color: string; // hex
  thumbnail_url: string | null; first_seen_sec: number; box_2d: [number, number, number, number];
  mask_url: string | null; overlay_url: string | null; source: "auto" | "point";
  edit: VariableEdit;
}

interface VideoMeta { filename: string; url: string; width: number; height: number; fps: number; duration: number; has_audio: boolean; }
interface Keyframe { index: number; sec: number; url: string; }
interface TranscriptSegment { start: number; end: number; text: string; }

type JobStatus = "uploaded" | "discovering" | "ready" | "rendering" | "done" | "error";
interface Job {
  id: string; created_at: string; status: JobStatus;
  stage: string; progress: number; message: string; log: string[];
  video: VideoMeta; keyframes: Keyframe[]; audio_url: string | null;
  variables: Variable[];
  transcript: TranscriptSegment[];
  output_url: string | null; error: string | null;
}

interface RenderRequest {
  video: { resolution: "480p" | "720p" | "1080p"; quality: "draft" | "balanced" | "high"; motion_strength: number; scene_prompt: string; seed: number; seed_locked: boolean; };
  audio: {
    mode: "keep" | "modify"; separate_stems: boolean; edited_script: string; segments: TranscriptSegment[];
    voice: string; music_layer_url: string | null;
    dialogue_volume: number; background_volume: number; music_volume: number; // 0..2
    pitch_semitones: number; reverb: "none" | "room" | "hall" | "cathedral";
  };
  providers?: { video?: VideoProvider; audio?: AudioProvider };
}
```

## Render stages (Job.stage)
`Detecting Variables` → `Tracking Masks` → `Rendering Pass i/N` → `Processing Audio` → `Muxing Final MP4` → `Done`
