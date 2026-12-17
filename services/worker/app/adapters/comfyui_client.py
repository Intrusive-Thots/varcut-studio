"""Headless ComfyUI API client (ws://127.0.0.1:8188) for Wan 2.2 VACE & Wan 2.2 Animate."""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Callable

import httpx
import websockets

from app.config import detect_gpu, settings
from app.models import RenderVideoSettings, Variable

PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")

DEFAULT_VACE_CANDIDATES = (
    "wan2.2_fun_vace_high_noise_14B_fp8_scaled.safetensors",
    "Wan2.2-VACE-Fun-A14B-high-noise-Q5_K_M.gguf",
    "Wan2.2-VACE-Fun-A14B-high-noise-Q4_K_M.gguf",
    "Wan2_1_VACE_1_3B_preview_bf16.safetensors",
)
DEFAULT_ANIMATE_CANDIDATES = (
    "Wan2_2-Animate-14B_fp8_scaled_e4m3fn_KJ_v2.safetensors",
    "Wan2_2-Animate-14B_fp8_e4m3fn_scaled_KJ.safetensors",
    "Wan2.2-Animate-14B-Q5_K_M.gguf",
    "Wan2.2-Animate-14B-Q4_K_M.gguf",
)


def _pick_comfy_model(subdir: str, candidates: tuple[str, ...], env_var: str, fallback: str) -> str:
    override = os.getenv(env_var, "").strip()
    if override:
        return override
    folder = settings.comfyui_dir / "models" / subdir
    if folder.exists():
        for name in candidates:
            if (folder / name).exists():
                return name
        for p in sorted(folder.iterdir()):
            if p.is_file() and p.suffix.lower() in {".safetensors", ".gguf", ".onnx", ".pt"}:
                if any(tok in p.name.lower() for tok in ("vace", "animate", "vae", "umt5", "clip", "vitpose", "yolo")):
                    # Match family for diffusion_models so VACE doesn't pick Animate or vice versa
                    if subdir == "diffusion_models":
                        want_anim = "animate" in fallback.lower()
                        has_anim = "animate" in p.name.lower()
                        if want_anim != has_anim:
                            continue
                    return p.name
    return fallback


def select_template(variable: Variable) -> str:
    """Choose Wan 2.2 Animate for full character swaps, Wan 2.2 VACE for object/outfit/background/removal."""
    if variable.category == "character" and variable.edit.action in ("replace_prompt", "replace_image"):
        return "wan22_animate_swap.json"
    return "wan22_vace_swap.json"


def _replace_value(node: Any, params: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        return {k: _replace_value(v, params) for k, v in node.items()}
    if isinstance(node, list):
        return [_replace_value(v, params) for v in node]
    if isinstance(node, str):
        exact = PLACEHOLDER_RE.fullmatch(node)
        if exact:
            token = exact.group(1)
            if token not in params:
                raise ValueError(f"Missing ComfyUI workflow parameter: {token}")
            return params[token]

        def _sub(match: re.Match[str]) -> str:
            token = match.group(1)
            if token not in params:
                raise ValueError(f"Missing ComfyUI workflow parameter: {token}")
            return str(params[token])

        return PLACEHOLDER_RE.sub(_sub, node)
    return node


def build_workflow_payload(
    template_name: str,
    params: dict[str, Any],
    workflows_dir: Path | None = None,
) -> dict[str, Any]:
    wdir = workflows_dir or settings.workflows_dir
    template_path = wdir / template_name
    if not template_path.exists():
        raise FileNotFoundError(f"Workflow template not found: {template_path}")
    raw = json.loads(template_path.read_text())
    resolved = _replace_value(raw, params)
    serialized = json.dumps(resolved)
    leftover = PLACEHOLDER_RE.findall(serialized)
    if leftover:
        raise ValueError(f"Unresolved workflow placeholders: {leftover}")
    return resolved


def build_workflow_params(
    *,
    source_name: str,
    mask_name: str,
    reference_name: str,
    variable: Variable,
    video_cfg: RenderVideoSettings,
    fps: float,
    width: int,
    height: int,
    num_frames: int,
    output_prefix: str,
) -> dict[str, Any]:
    steps_map = {"draft": 12, "balanced": 24, "high": 36}
    steps = steps_map.get(video_cfg.quality, 24)

    action = variable.edit.action
    target = (variable.edit.prompt or variable.label).strip()
    if action == "remove":
        positive = f"clean seamless background where {variable.label} was removed, consistent lighting, photorealistic"
    elif action == "swap_texture":
        positive = f"replace {variable.label} outfit/texture with {target}, preserve body pose and lighting"
    else:
        positive = f"replace {variable.label} with {target}, seamless integration, consistent camera motion"

    if video_cfg.scene_prompt.strip():
        positive = f"{positive}, {video_cfg.scene_prompt.strip()}"

    aligned_w = max(256, (int(width) // 16) * 16)
    aligned_h = max(256, (int(height) // 16) * 16)
    aligned_frames = ((max(17, int(num_frames)) - 1) // 4) * 4 + 1
    onnx_device = "CUDAExecutionProvider" if detect_gpu() else "CPUExecutionProvider"

    return {
        "SOURCE_VIDEO": source_name,
        "MASK_VIDEO": mask_name,
        "REFERENCE_IMAGE": reference_name,
        "FPS": round(float(fps), 2),
        "WIDTH": aligned_w,
        "HEIGHT": aligned_h,
        "NUM_FRAMES": aligned_frames,
        "FEATHER_PX": float(variable.edit.feather),
        "MASK_STRENGTH": float(variable.edit.mask_strength),
        "COLOR_MATCH": float(variable.edit.color_match),
        "MOTION_STRENGTH": float(video_cfg.motion_strength),
        "WAN_MODEL": _pick_comfy_model(
            "diffusion_models",
            DEFAULT_VACE_CANDIDATES,
            "WAN_VACE_MODEL",
            DEFAULT_VACE_CANDIDATES[0],
        ),
        "WAN_ANIMATE_MODEL": _pick_comfy_model(
            "diffusion_models",
            DEFAULT_ANIMATE_CANDIDATES,
            "WAN_ANIMATE_MODEL",
            DEFAULT_ANIMATE_CANDIDATES[0],
        ),
        "WAN_VAE": _pick_comfy_model(
            "vae",
            ("Wan2_1_VAE_bf16.safetensors", "wan2.2_vae.safetensors"),
            "WAN_VAE_MODEL",
            "Wan2_1_VAE_bf16.safetensors",
        ),
        "TEXT_ENCODER": _pick_comfy_model(
            "text_encoders",
            ("umt5-xxl-enc-fp8_e4m3fn.safetensors", "umt5-xxl-enc-bf16.safetensors"),
            "WAN_TEXT_ENCODER",
            "umt5-xxl-enc-fp8_e4m3fn.safetensors",
        ),
        "CLIP_VISION_MODEL": _pick_comfy_model(
            "clip_vision",
            ("clip_vision_h.safetensors",),
            "WAN_CLIP_VISION_MODEL",
            "clip_vision_h.safetensors",
        ),
        "VITPOSE_MODEL": _pick_comfy_model(
            "detection",
            ("vitpose-l-wholebody.onnx", "vitpose_h_wholebody_model.onnx"),
            "WAN_VITPOSE_MODEL",
            "vitpose-l-wholebody.onnx",
        ),
        "YOLO_MODEL": _pick_comfy_model(
            "detection",
            ("yolov10m.onnx",),
            "WAN_YOLO_MODEL",
            "yolov10m.onnx",
        ),
        "ONNX_DEVICE": onnx_device,
        "POSITIVE_PROMPT": positive,
        "NEGATIVE_PROMPT": "flicker, blurry, distorted limbs, watermark, artifacts, overexposed",
        "STEPS": steps,
        "CFG": 6.0,
        "SEED": int(video_cfg.seed),
        "OUTPUT_PREFIX": output_prefix,
    }


async def _upload_media(client: httpx.AsyncClient, base_url: str, file_path: Path) -> str:
    with file_path.open("rb") as fh:
        files = {"image": (file_path.name, fh, "application/octet-stream")}
        data = {"overwrite": "true"}
        resp = await client.post(f"{base_url}/upload/image", files=files, data=data)
        resp.raise_for_status()
        payload = resp.json()
        return str(payload.get("name") or file_path.name)


async def run_comfyui_pass(
    input_video: Path,
    mask_video: Path,
    ref_image: Path | None,
    variable: Variable,
    video_cfg: RenderVideoSettings,
    video_meta: dict,
    out_video: Path,
    on_progress: Callable[[int, str], None] | None = None,
) -> Path:
    base_url = settings.comfyui_url.rstrip("/")
    ws_base = base_url.replace("http://", "ws://").replace("https://", "wss://")
    client_id = uuid.uuid4().hex

    target_h = {"480p": 480, "720p": 720, "1080p": 1080}.get(video_cfg.resolution, 720)
    src_w = int(video_meta.get("width") or 1280)
    src_h = int(video_meta.get("height") or 720)
    target_w = max(256, int(round((src_w / max(src_h, 1)) * target_h / 16)) * 16)
    target_h = max(256, (target_h // 16) * 16)
    fps = float(video_meta.get("fps") or 24.0)
    duration = float(video_meta.get("duration") or 4.0)
    num_frames = ((max(17, int(round(fps * duration))) - 1) // 4) * 4 + 1

    # ComfyUI LoadImage expects an uploaded image even if prompt-only
    effective_ref = ref_image
    cleanup_ref = False
    if effective_ref is None or not effective_ref.exists():
        from PIL import Image

        tmp_ref = out_video.parent / f"_blank_ref_{variable.id}.png"
        tmp_ref.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), (128, 128, 128)).save(tmp_ref)
        effective_ref = tmp_ref
        cleanup_ref = True

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            src_name = await _upload_media(client, base_url, input_video)
            mask_name = await _upload_media(client, base_url, mask_video)
            ref_name = await _upload_media(client, base_url, effective_ref)

            template = select_template(variable)
            params = build_workflow_params(
                source_name=src_name,
                mask_name=mask_name,
                reference_name=ref_name,
                variable=variable,
                video_cfg=video_cfg,
                fps=fps,
                width=target_w,
                height=target_h,
                num_frames=num_frames,
                output_prefix=f"varcut_{variable.id}",
            )
            workflow = build_workflow_payload(template, params)

            ws_url = f"{ws_base}/ws?clientId={client_id}"
            async with websockets.connect(ws_url) as ws:
                q_resp = await client.post(
                    f"{base_url}/prompt",
                    json={"prompt": workflow, "client_id": client_id},
                )
                if q_resp.status_code >= 400:
                    raise RuntimeError(f"ComfyUI rejected workflow ({q_resp.status_code}): {q_resp.text[:500]}")
                prompt_id = q_resp.json()["prompt_id"]

                while True:
                    raw_msg = await ws.recv()
                    if isinstance(raw_msg, bytes):
                        continue
                    msg = json.loads(raw_msg)
                    mtype = msg.get("type")
                    mdata = msg.get("data") or {}
                    if mtype == "progress" and mdata.get("prompt_id") == prompt_id:
                        val = int(mdata.get("value", 0))
                        mx = max(1, int(mdata.get("max", 1)))
                        if on_progress:
                            on_progress(int(val / mx * 100), f"ComfyUI sampling step {val}/{mx}")
                    elif mtype == "executing" and mdata.get("prompt_id") == prompt_id and mdata.get("node") is None:
                        break
                    elif mtype == "execution_error" and mdata.get("prompt_id") == prompt_id:
                        raise RuntimeError(f"ComfyUI execution error: {mdata.get('exception_message', 'unknown')}")

            hist_resp = await client.get(f"{base_url}/history/{prompt_id}")
            hist_resp.raise_for_status()
            history = hist_resp.json().get(prompt_id, {})
            outputs = history.get("outputs", {})
            video_entry = None
            for node_out in outputs.values():
                for key_name in ("gifs", "videos"):
                    if key_name in node_out and node_out[key_name]:
                        video_entry = node_out[key_name][0]
                        break
                if video_entry:
                    break
            if not video_entry:
                raise RuntimeError("ComfyUI finished without producing a video output")

            dl = await client.get(
                f"{base_url}/view",
                params={
                    "filename": video_entry["filename"],
                    "subfolder": video_entry.get("subfolder", ""),
                    "type": video_entry.get("type", "output"),
                },
            )
            dl.raise_for_status()
            out_video.parent.mkdir(parents=True, exist_ok=True)
            out_video.write_bytes(dl.content)
            return out_video
    finally:
        if cleanup_ref and effective_ref and effective_ref.exists():
            effective_ref.unlink(missing_ok=True)
