"""Pydantic v2 API contracts matching docs/API.md."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

VARIABLE_COLORS: list[str] = [
    "#f59e0b",
    "#10b981",
    "#38bdf8",
    "#f43f5e",
    "#eab308",
    "#14b8a6",
    "#fb923c",
]

VisionProvider = Literal["auto", "local", "cloud", "mock"]
VideoProvider = Literal["auto", "comfyui", "fal", "runway", "mock"]
AudioProvider = Literal["auto", "local", "elevenlabs", "mock"]
RuntimeMode = Literal["hybrid", "free_local", "optimal_cloud"]
Category = Literal["character", "object", "wardrobe", "background"]
ActionMode = Literal["keep", "replace_prompt", "replace_image", "swap_texture", "remove"]
JobStatus = Literal["uploaded", "discovering", "ready", "rendering", "done", "error"]
ReverbPreset = Literal["none", "room", "hall", "cathedral"]


class ProviderConfig(BaseModel):
    mode: RuntimeMode = "hybrid"
    vision: VisionProvider = "auto"
    video: VideoProvider = "auto"
    audio: AudioProvider = "auto"
    dry_run: bool = False


class ProviderConfigPatch(BaseModel):
    mode: RuntimeMode | None = None
    vision: VisionProvider | None = None
    video: VideoProvider | None = None
    audio: AudioProvider | None = None
    dry_run: bool | None = None


class HealthKeys(BaseModel):
    fal: bool = False
    gemini: bool = False
    elevenlabs: bool = False
    runway: bool = False
    hf: bool = False


class HealthLocalModels(BaseModel):
    torch: bool = False
    transformers: bool = False
    sam2: bool = False
    faster_whisper: bool = False
    demucs: bool = False
    kokoro: bool = False


class Health(BaseModel):
    ok: bool = True
    version: str = "0.1.0"
    ffmpeg: bool = False
    comfyui_online: bool = False
    gpu: str | None = None
    keys: HealthKeys
    local_models: HealthLocalModels
    config: ProviderConfig


class VariableEdit(BaseModel):
    action: ActionMode = "keep"
    prompt: str = ""
    reference_image_url: str | None = None
    reference_cutout_url: str | None = None
    mask_strength: float = Field(default=0.9, ge=0.0, le=1.0)
    feather: float = Field(default=8.0, ge=0.0, le=50.0)
    color_match: float = Field(default=0.85, ge=0.0, le=1.0)


class VariableEditPatch(BaseModel):
    action: ActionMode | None = None
    prompt: str | None = None
    reference_image_url: str | None = None
    reference_cutout_url: str | None = None
    mask_strength: float | None = Field(default=None, ge=0.0, le=1.0)
    feather: float | None = Field(default=None, ge=0.0, le=50.0)
    color_match: float | None = Field(default=None, ge=0.0, le=1.0)


class Variable(BaseModel):
    id: str
    label: str
    category: Category = "object"
    color: str
    thumbnail_url: str | None = None
    first_seen_sec: float = 0.0
    box_2d: list[int] = Field(default_factory=lambda: [100, 100, 900, 900])
    mask_url: str | None = None
    overlay_url: str | None = None
    source: Literal["auto", "point"] = "auto"
    edit: VariableEdit = Field(default_factory=VariableEdit)


class PatchVariableRequest(BaseModel):
    label: str | None = None
    category: Category | None = None
    edit: VariableEditPatch | None = None


class VideoMeta(BaseModel):
    filename: str
    url: str
    width: int
    height: int
    fps: float
    duration: float
    has_audio: bool


class Keyframe(BaseModel):
    index: int
    sec: float
    url: str


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str


class Job(BaseModel):
    id: str
    created_at: str
    status: JobStatus = "uploaded"
    stage: str = "Uploaded"
    progress: int = Field(default=0, ge=0, le=100)
    message: str = ""
    log: list[str] = Field(default_factory=list)
    video: VideoMeta
    keyframes: list[Keyframe] = Field(default_factory=list)
    audio_url: str | None = None
    variables: list[Variable] = Field(default_factory=list)
    transcript: list[TranscriptSegment] = Field(default_factory=list)
    output_url: str | None = None
    error: str | None = None


class DiscoverRequest(BaseModel):
    provider: VisionProvider | None = None


class AddPointVariableRequest(BaseModel):
    sec: float = Field(default=0.0, ge=0.0)
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    label: str | None = None
    category: Category = "object"


class RenderVideoSettings(BaseModel):
    resolution: Literal["480p", "720p", "1080p"] = "720p"
    quality: Literal["draft", "balanced", "high"] = "balanced"
    motion_strength: float = Field(default=0.85, ge=0.1, le=1.0)
    scene_prompt: str = ""
    seed: int = 424242
    seed_locked: bool = True


class RenderAudioSettings(BaseModel):
    mode: Literal["keep", "modify"] = "keep"
    separate_stems: bool = True
    edited_script: str = ""
    segments: list[TranscriptSegment] = Field(default_factory=list)
    voice: str = "af_heart"
    music_layer_url: str | None = None
    dialogue_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    background_volume: float = Field(default=0.8, ge=0.0, le=2.0)
    music_volume: float = Field(default=0.5, ge=0.0, le=2.0)
    pitch_semitones: float = Field(default=0.0, ge=-12.0, le=12.0)
    reverb: ReverbPreset = "none"


class RenderProviders(BaseModel):
    video: VideoProvider | None = None
    audio: AudioProvider | None = None


class RenderRequest(BaseModel):
    video: RenderVideoSettings = Field(default_factory=RenderVideoSettings)
    audio: RenderAudioSettings = Field(default_factory=RenderAudioSettings)
    providers: RenderProviders | None = None
