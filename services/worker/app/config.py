"""Runtime configuration for the VarCut worker.

Reads the monorepo root `.env` (and `services/worker/.env` if present). Provider
selection is mutable at runtime through `PUT /config` and persisted to
`<DATA_DIR>/provider_config.json`.
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

try:  # python-dotenv is a hard dependency, but keep import failure non-fatal for tooling
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None  # type: ignore

WORKER_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = WORKER_DIR.parents[1]

if load_dotenv:
    load_dotenv(REPO_ROOT / ".env", override=False)
    load_dotenv(WORKER_DIR / ".env", override=False)

_hf_home = os.getenv("HF_HOME", "").strip()
if _hf_home:
    _hf_anchor = Path(_hf_home).anchor
    if _hf_anchor and not Path(_hf_anchor).exists():
        _fallback_hf = REPO_ROOT / "runtime" / ".hf_cache"
        _fallback_hf.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(_fallback_hf)


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("VARCUT_DATA_DIR", str(REPO_ROOT / "data"))).resolve())
    workflows_dir: Path = field(default_factory=lambda: Path(os.getenv("VARCUT_WORKFLOWS_DIR", str(REPO_ROOT / "workflows"))).resolve())
    models_dir: Path = field(default_factory=lambda: Path(os.getenv("VARCUT_MODELS_DIR", str(REPO_ROOT / "runtime" / "models"))).resolve())
    comfyui_url: str = field(default_factory=lambda: os.getenv("COMFYUI_URL", "http://127.0.0.1:8188"))
    comfyui_dir: Path = field(default_factory=lambda: Path(os.getenv("COMFYUI_DIR", str(REPO_ROOT / "runtime" / "ComfyUI"))).resolve())
    cors_origins: list[str] = field(default_factory=lambda: [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()])
    max_upload_mb: int = field(default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB", "300")))

    # Provider defaults
    mode: str = field(default_factory=lambda: os.getenv("VARCUT_MODE", "hybrid"))
    vision_provider: str = field(default_factory=lambda: os.getenv("VISION_PROVIDER", "auto"))
    video_provider: str = field(default_factory=lambda: os.getenv("VIDEO_PROVIDER", "auto"))
    audio_provider: str = field(default_factory=lambda: os.getenv("AUDIO_PROVIDER", "auto"))
    dry_run: bool = field(default_factory=lambda: _bool("VARCUT_DRY_RUN", False))

    # Model choices
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    local_vlm: str = field(default_factory=lambda: os.getenv("LOCAL_VLM", "Qwen/Qwen2.5-VL-3B-Instruct"))
    sam2_checkpoint: str = field(default_factory=lambda: os.getenv("SAM2_CHECKPOINT", "sam2.1_hiera_small.pt"))
    sam2_config: str = field(default_factory=lambda: os.getenv("SAM2_CONFIG", "configs/sam2.1/sam2.1_hiera_s.yaml"))
    fal_model: str = field(default_factory=lambda: os.getenv("FAL_VIDEO_MODEL", "fal-ai/kling-video/o1/video-to-video/edit"))
    runway_model: str = field(default_factory=lambda: os.getenv("RUNWAY_MODEL", "aleph2"))
    whisper_model: str = field(default_factory=lambda: os.getenv("WHISPER_MODEL", "small"))
    elevenlabs_voice_id: str = field(default_factory=lambda: os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM"))

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def provider_config_path(self) -> Path:
        return self.data_dir / "provider_config.json"


def key(name: str) -> str | None:
    v = os.getenv(name, "").strip()
    return v or None


def keys_present() -> dict[str, bool]:
    return {
        "fal": bool(key("FAL_KEY")),
        "gemini": bool(key("GEMINI_API_KEY") or key("GOOGLE_API_KEY")),
        "elevenlabs": bool(key("ELEVENLABS_API_KEY")),
        "runway": bool(key("RUNWAY_API_SECRET") or key("RUNWAYML_API_SECRET")),
        "hf": bool(key("HF_TOKEN")),
    }


def has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def module_available(name: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def detect_gpu() -> str | None:
    if shutil.which("nvidia-smi"):
        import subprocess

        try:
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=5,
            )
            out = res.stdout.strip()
            if res.returncode == 0 and out:
                return out.splitlines()[0]
        except Exception:
            pass
    try:
        import torch

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            return f"{props.name}, {round(props.total_memory / (1024**3), 1)} GB"
        if hasattr(torch, "xpu") and torch.xpu.is_available():
            props = torch.xpu.get_device_properties(0)
            return f"{props.name}, {round(props.total_memory / (1024**3), 1)} GB (XPU)"
    except Exception:
        pass
    return None


def get_torch_device() -> str:
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch, "xpu") and torch.xpu.is_available():
            return "xpu"
    except Exception:
        pass
    return "cpu"


VALID = {
    "mode": {"hybrid", "free_local", "optimal_cloud"},
    "vision": {"auto", "local", "cloud", "mock"},
    "video": {"auto", "comfyui", "fal", "runway", "mock"},
    "audio": {"auto", "local", "elevenlabs", "mock"},
}


class ProviderConfigStore:
    """Holds the user-selected provider config (Provider Toggle in the UI)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._cfg = {
            "mode": settings.mode if settings.mode in VALID["mode"] else "hybrid",
            "vision": settings.vision_provider,
            "video": settings.video_provider,
            "audio": settings.audio_provider,
            "dry_run": settings.dry_run,
        }
        p = settings.provider_config_path
        if p.exists():
            try:
                self._cfg.update(json.loads(p.read_text()))
            except Exception:
                pass

    def get(self) -> dict:
        return dict(self._cfg)

    def update(self, patch: dict) -> dict:
        for k, v in patch.items():
            if v is None:
                continue
            if k == "dry_run":
                self._cfg[k] = bool(v)
            elif k in VALID:
                if v not in VALID[k]:
                    raise ValueError(f"Invalid value for {k}: {v!r}. Allowed: {sorted(VALID[k])}")
                self._cfg[k] = v
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings.provider_config_path.write_text(json.dumps(self._cfg, indent=2))
        return self.get()


def resolve_provider(kind: str, requested: str | None, cfg: dict) -> str:
    """Resolve "auto" to a concrete provider given mode, keys and installed libs.

    Returns one of the concrete names, or "mock" when nothing real is usable.
    """
    if cfg.get("dry_run"):
        return "mock"
    choice = requested or cfg.get(kind, "auto")
    if choice != "auto":
        return choice
    mode = cfg.get("mode", "hybrid")
    keys = keys_present()
    vlm_weights_ready = (settings.models_dir / "vlm" / Path(settings.local_vlm).name / "config.json").exists() or Path(
        settings.local_vlm
    ).exists()
    local_ok = {
        "vision": module_available("transformers")
        and module_available("torch")
        and (vlm_weights_ready or bool(detect_gpu())),
        "video": comfyui_reachable(),
        "audio": module_available("faster_whisper"),
    }[kind]
    cloud_choice = {
        "vision": "cloud" if keys["gemini"] else None,
        "video": "fal" if keys["fal"] else ("runway" if keys["runway"] else None),
        "audio": "elevenlabs" if keys["elevenlabs"] else None,
    }[kind]
    local_choice = {"vision": "local", "video": "comfyui", "audio": "local"}[kind]
    order: list[str | None]
    if mode == "free_local":
        order = [local_choice if local_ok else None]
    elif mode == "optimal_cloud":
        order = [cloud_choice]
    else:  # hybrid: prefer cloud for speed when keys exist, else local
        order = [cloud_choice, local_choice if local_ok else None]
    for o in order:
        if o:
            return o
    return "mock"


def comfyui_reachable(url: str | None = None, timeout: float = 0.8) -> bool:
    import httpx

    url = url or os.getenv("COMFYUI_URL", "http://127.0.0.1:8188")
    try:
        r = httpx.get(f"{url.rstrip('/')}/system_stats", timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


settings = Settings()
