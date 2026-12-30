#!/usr/bin/env python3
"""VRAM-aware local model downloader for VarCut Studio (Free Local / Hybrid).

Checks available GPU VRAM (8GB / 12GB / 16GB / 24GB+) and downloads matching
quantized checkpoints via `huggingface_hub` into `./runtime/models` and
(when present) `./runtime/ComfyUI/models`.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class ModelSpec:
    name: str
    repo_id: str
    filename: str | None  # None => snapshot_download
    target_subdir: str
    comfy_subdir: str | None = None
    group: str = "core"
    note: str = ""


def detect_vram_gb() -> float:
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True,
            ).stdout.strip()
            if out:
                mb = float(out.splitlines()[0].strip())
                return round(mb / 1024.0, 2)
        except Exception:
            pass
    try:
        import torch

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            return round(props.total_memory / (1024**3), 2)
        if hasattr(torch, "xpu") and torch.xpu.is_available():
            props = torch.xpu.get_device_properties(0)
            return round(props.total_memory / (1024**3), 2)
    except Exception:
        pass
    return 0.0


def select_tier(vram_gb: float, explicit_tier: str | None = None) -> str:
    if explicit_tier:
        return explicit_tier.lower()
    if vram_gb >= 22:
        return "24gb"
    if vram_gb >= 15:
        return "16gb"
    if vram_gb >= 11:
        return "12gb"
    return "8gb"


def build_manifest(tier: str, *, skip_wan_diffusion: bool = False) -> list[ModelSpec]:
    specs: list[ModelSpec] = [
        # Shared Vision VLM & Local TTS
        ModelSpec(
            name="Qwen2.5-VL-3B-Instruct (Variable Discovery)",
            repo_id="Qwen/Qwen2.5-VL-3B-Instruct",
            filename=None,
            target_subdir="vlm/Qwen2.5-VL-3B-Instruct",
            group="vlm",
            note="~7.5 GB bf16 vision-language entity detector",
        ),
        ModelSpec(
            name="Kokoro-82M (Local Audio Studio TTS)",
            repo_id="hexgrad/Kokoro-82M",
            filename=None,
            target_subdir="tts/Kokoro-82M",
            group="tts",
            note="~350 MB fast local voice synthesis",
        ),
        # Wan 2.2 Animate Pose / Face / CLIP Vision preprocessing models
        ModelSpec(
            name="YOLOv10m ONNX Detector (Wan 2.2 Animate Pose)",
            repo_id="Wan-AI/Wan2.2-Animate-14B",
            filename="process_checkpoint/det/yolov10m.onnx",
            target_subdir="detection",
            comfy_subdir="detection",
            group="pose",
            note="~60 MB human/face detector for ComfyUI-WanAnimatePreprocess",
        ),
        ModelSpec(
            name="ViTPose-Large Wholebody ONNX (Wan 2.2 Animate Pose)",
            repo_id="JunkyByte/easy_ViTPose",
            filename="onnx/wholebody/vitpose-l-wholebody.onnx",
            target_subdir="detection",
            comfy_subdir="detection",
            group="pose",
            note="~1.2 GB wholebody skeleton keypoint model",
        ),
    ]

    if tier in {"8gb", "12gb"}:
        specs.append(
            ModelSpec(
                name="SAM 2.1 Hiera Small (Mask Tracker)",
                repo_id="facebook/sam2.1-hiera-small",
                filename="sam2.1_hiera_small.pt",
                target_subdir="sam2",
                group="sam2",
                note="~185 MB low-VRAM video mask propagation",
            )
        )
    else:
        specs.append(
            ModelSpec(
                name="SAM 2.1 Hiera Base+ (Mask Tracker)",
                repo_id="facebook/sam2.1-hiera-base-plus",
                filename="sam2.1_hiera_base_plus.pt",
                target_subdir="sam2",
                group="sam2",
                note="~325 MB high-precision video mask propagation",
            )
        )

    if skip_wan_diffusion:
        return specs

    # Shared Wan 2.2 VAE + UMT5 Text Encoder + CLIP Vision H
    specs.extend(
        [
            ModelSpec(
                name="Wan 2.1/2.2 VAE (BF16)",
                repo_id="Kijai/WanVideo_comfy",
                filename="Wan2_1_VAE_bf16.safetensors",
                target_subdir="wan",
                comfy_subdir="vae",
                group="wan",
                note="~254 MB Wan video VAE",
            ),
            ModelSpec(
                name="UMT5-XXL FP8 Text Encoder",
                repo_id="Kijai/WanVideo_comfy",
                filename="umt5-xxl-enc-fp8_e4m3fn.safetensors",
                target_subdir="wan",
                comfy_subdir="text_encoders",
                group="wan",
                note="~6.7 GB FP8 text encoder",
            ),
            ModelSpec(
                name="CLIP Vision H (Wan 2.2 Animate Reference Encoder)",
                repo_id="Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                filename="split_files/clip_vision/clip_vision_h.safetensors",
                target_subdir="wan",
                comfy_subdir="clip_vision",
                group="wan",
                note="~1.26 GB CLIP Vision H encoder",
            ),
        ]
    )

    if tier in {"8gb", "12gb"}:
        q_tag = "Q4_K_M" if tier == "8gb" else "Q5_K_M"
        specs.append(
            ModelSpec(
                name=f"Wan 2.2 VACE Fun A14B GGUF ({tier.upper()} {q_tag})",
                repo_id="QuantStack/Wan2.2-VACE-Fun-A14B-GGUF",
                filename=f"HighNoise/Wan2.2-VACE-Fun-A14B-high-noise-{q_tag}.gguf",
                target_subdir="wan",
                comfy_subdir="diffusion_models",
                group="wan",
                note=f"Quantized {q_tag} GGUF for <=12GB VRAM",
            )
        )
        specs.append(
            ModelSpec(
                name=f"Wan 2.2 Animate 14B GGUF ({tier.upper()} {q_tag})",
                repo_id="QuantStack/Wan2.2-Animate-14B-GGUF",
                filename=f"Wan2.2-Animate-14B-{q_tag}.gguf",
                target_subdir="wan",
                comfy_subdir="diffusion_models",
                group="wan",
                note=f"Quantized {q_tag} full character swap GGUF",
            )
        )
    else:  # 16gb / 24gb+
        specs.append(
            ModelSpec(
                name=f"Wan 2.2 VACE Fun 14B FP8 Scaled ({tier.upper()})",
                repo_id="Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
                filename="split_files/diffusion_models/wan2.2_fun_vace_high_noise_14B_fp8_scaled.safetensors",
                target_subdir="wan",
                comfy_subdir="diffusion_models",
                group="wan",
                note="FP8 scaled Wan 2.2 VACE diffusion weights",
            )
        )
        specs.append(
            ModelSpec(
                name=f"Wan 2.2 Animate 14B FP8 Scaled ({tier.upper()})",
                repo_id="Kijai/WanVideo_comfy_fp8_scaled",
                filename="Wan22Animate/Wan2_2-Animate-14B_fp8_scaled_e4m3fn_KJ_v2.safetensors",
                target_subdir="wan",
                comfy_subdir="diffusion_models",
                group="wan",
                note="FP8 scaled full character swap preserving pose & expression",
            )
        )
    return specs


def main() -> int:
    parser = argparse.ArgumentParser(description="Download VRAM-matched local models for VarCut Studio")
    parser.add_argument("--vram-gb", type=float, default=None, help="Override detected GPU VRAM in GB")
    parser.add_argument("--tier", choices=["8gb", "12gb", "16gb", "24gb"], default=None, help="Explicit VRAM tier")
    parser.add_argument("--models-dir", type=Path, default=ROOT_DIR / "runtime" / "models")
    parser.add_argument("--comfyui-dir", type=Path, default=ROOT_DIR / "runtime" / "ComfyUI")
    parser.add_argument(
        "--skip-wan",
        action="store_true",
        help="Download VLM, SAM 2.1, Kokoro TTS, and ONNX pose weights without 14B Wan diffusion checkpoints",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print selected weights without downloading")
    args = parser.parse_args()

    vram_gb = args.vram_gb if args.vram_gb is not None else detect_vram_gb()
    tier = select_tier(vram_gb, args.tier)
    manifest = build_manifest(tier, skip_wan_diffusion=args.skip_wan)

    print(f"Detected VRAM: {vram_gb:.1f} GB -> Selected Tier: {tier.upper()}")
    print(f"Models Dir:    {args.models_dir}")
    print("-" * 72)
    for item in manifest:
        target = item.filename or "<full repo snapshot>"
        print(f"  * {item.name}\n    repo={item.repo_id}  file={target}  {item.note}")

    if args.dry_run:
        print("\n[Dry-run] Skipping actual Hugging Face downloads.")
        return 0

    hf_home = os.getenv("HF_HOME", "").strip()
    if hf_home:
        hf_anchor = Path(hf_home).anchor
        if hf_anchor and not Path(hf_anchor).exists():
            fallback_hf = args.models_dir.parent / ".hf_cache"
            fallback_hf.mkdir(parents=True, exist_ok=True)
            os.environ["HF_HOME"] = str(fallback_hf)
            print(f"[INFO] HF_HOME '{hf_home}' drive is unavailable; using {fallback_hf}")

    try:
        from huggingface_hub import hf_hub_download, snapshot_download
    except ImportError:
        print("Error: huggingface_hub is not installed. Run ./scripts/setup.sh first.")
        return 1

    token = os.getenv("HF_TOKEN") or None
    args.models_dir.mkdir(parents=True, exist_ok=True)
    comfy_models = args.comfyui_dir / "models"

    for item in manifest:
        dest_dir = args.models_dir / item.target_subdir
        dest_dir.mkdir(parents=True, exist_ok=True)
        print(f"\nDownloading {item.name}...")
        if item.filename:
            downloaded = Path(
                hf_hub_download(
                    repo_id=item.repo_id,
                    filename=item.filename,
                    local_dir=str(dest_dir),
                    token=token,
                )
            )
            flat_target = dest_dir / Path(item.filename).name
            if downloaded.resolve() != flat_target.resolve() and not flat_target.exists():
                try:
                    flat_target.symlink_to(downloaded.resolve())
                except OSError:
                    shutil.copy2(downloaded, flat_target)
            if item.comfy_subdir and args.comfyui_dir.exists():
                link_dir = comfy_models / item.comfy_subdir
                link_dir.mkdir(parents=True, exist_ok=True)
                link_path = link_dir / Path(item.filename).name
                if not link_path.exists():
                    try:
                        link_path.symlink_to(downloaded.resolve())
                    except OSError:
                        shutil.copy2(downloaded, link_path)
        else:
            snapshot_download(
                repo_id=item.repo_id,
                local_dir=str(dest_dir),
                token=token,
            )

    print("\nAll selected models downloaded successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
