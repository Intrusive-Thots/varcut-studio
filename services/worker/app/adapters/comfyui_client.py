"""Headless ComfyUI API client (ws://127.0.0.1:8188) for Wan 2.2 VACE & Wan 2.2 Animate."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable

import httpx
import websockets

from app.adapters.ffmpeg_utils import count_video_frames, probe_video
from app.config import get_torch_device, settings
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


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    cleaned = raw.split("#", 1)[0].strip()
    if not cleaned:
        return default
    try:
        return int(cleaned)
    except ValueError:
        return default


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
                low = p.name.lower()
                if any(tok in low for tok in ("vace", "animate", "vae", "umt5", "clip", "vitpose", "yolo")):
                    # Match family for diffusion_models so VACE doesn't pick Animate or vice versa
                    if subdir == "diffusion_models":
                        want_anim = "animate" in fallback.lower()
                        has_anim = "animate" in low
                        if want_anim != has_anim:
                            continue
                    # Match detector family so YOLO doesn't fall back to ViTPose or vice versa
                    elif subdir == "detection":
                        want_vitpose = "vitpose" in fallback.lower()
                        has_vitpose = "vitpose" in low
                        want_yolo = "yolo" in fallback.lower()
                        has_yolo = "yolo" in low
                        if want_vitpose and not has_vitpose:
                            continue
                        if want_yolo and not has_yolo:
                            continue
                    return p.name
    return fallback


def select_template(variable: Variable, has_ref: bool = True) -> str:
    """Choose Wan 2.2 Animate for character swaps with a reference image, Wan 2.2 VACE otherwise."""
    if variable.category == "character":
        if variable.edit.action == "replace_image":
            return "wan22_animate_swap.json"
        if variable.edit.action == "replace_prompt" and has_ref:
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
    onnx_override = os.getenv("WAN_ONNX_DEVICE", "").strip()
    onnx_device = onnx_override or (
        "CUDAExecutionProvider" if get_torch_device() == "cuda" else "CPUExecutionProvider"
    )

    return {
        "SOURCE_VIDEO": source_name,
        "MASK_VIDEO": mask_name,
        "REFERENCE_IMAGE": reference_name,
        "FPS": round(float(fps), 3),
        "WIDTH": aligned_w,
        "HEIGHT": aligned_h,
        "NUM_FRAMES": aligned_frames,
        "FRAME_WINDOW_SIZE": aligned_frames,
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
        "BLOCKS_TO_SWAP": _env_int("WAN_BLOCKS_TO_SWAP", 16),
        "VACE_BLOCKS_TO_SWAP": _env_int("WAN_VACE_BLOCKS_TO_SWAP", 2),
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


def normalize_mask_for_comfyui(
    mask_video: Path,
    out_video: Path,
    *,
    width: int,
    height: int,
    fps: float,
    num_frames: int,
    start_sec: float = 0.0,
) -> Path:
    """Re-encode a mask clip to exact target dimensions, fps, and exact frame count."""
    return _normalize_clip_for_comfyui(
        mask_video,
        out_video,
        width=width,
        height=height,
        fps=fps,
        num_frames=num_frames,
        start_sec=start_sec,
        grayscale=True,
    )


def _normalize_clip_for_comfyui(
    src_video: Path,
    out_video: Path,
    *,
    width: int,
    height: int,
    fps: float,
    num_frames: int,
    start_sec: float = 0.0,
    grayscale: bool = False,
) -> Path:
    out_video.parent.mkdir(parents=True, exist_ok=True)
    # Clamp seek when a clip/mask ends earlier than start_sec so we clone the last frame instead of writing 0 frames.
    effective_start = max(0.0, float(start_sec))
    if effective_start > 0.0:
        try:
            meta = probe_video(src_video)
            clip_dur = float(meta.get("duration") or 0.0)
            src_fps = max(1.0, float(meta.get("fps") or fps or 1.0))
            tail_margin = max(2.0 / src_fps, 2.0 / max(fps, 1.0))
            if clip_dur > 0.0 and effective_start >= clip_dur - (1.0 / src_fps):
                effective_start = max(0.0, clip_dur - tail_margin)
        except Exception:
            pass
    # Pad end by cloning the last frame so -frames:v always produces exact num_frames.
    pad_sec = max(2.0, num_frames / max(fps, 1.0) + 1.0)
    vf_parts = [
        f"fps={fps:.3f}",
        f"scale={width}:{height}:flags=bilinear",
        "setsar=1",
    ]
    if grayscale:
        vf_parts.append("format=gray")
    vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_sec:.2f}")
    cmd = ["ffmpeg", "-y", "-i", str(src_video)]
    if effective_start > 0.0:
        cmd.extend(["-ss", f"{effective_start:.3f}"])
    cmd.extend(
        [
            "-vf",
            ",".join(vf_parts),
            "-frames:v",
            str(int(num_frames)),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-pix_fmt",
            "yuv420p",
            str(out_video),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg clip normalize failed: {proc.stderr[-800:]}")
    return out_video


def _concat_videos(parts: list[Path], out_video: Path, max_frames: int | None = None) -> Path:
    if len(parts) == 1 and max_frames is None:
        shutil.copy2(parts[0], out_video)
        return out_video
    if len(parts) == 1:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(parts[0]),
                "-frames:v",
                str(int(max_frames)),
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                str(out_video),
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg trim failed: {proc.stderr[-800:]}")
        return out_video
    list_file = out_video.parent / f"_concat_{uuid.uuid4().hex[:8]}.txt"
    try:
        entries = []
        for p in parts:
            escaped = p.resolve().as_posix().replace("'", "'\\''")
            entries.append(f"file '{escaped}'")
        list_file.write_text("\n".join(entries), encoding="utf-8")
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
        ]
        if max_frames is not None and max_frames > 0:
            cmd.extend(["-frames:v", str(int(max_frames))])
        cmd.extend(
            [
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                str(out_video),
            ]
        )
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg concat failed: {proc.stderr[-800:]}")
        return out_video
    finally:
        list_file.unlink(missing_ok=True)


async def _run_single_comfyui_chunk(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    ws_base: str,
    input_chunk: Path,
    mask_chunk: Path,
    effective_ref: Path | None,
    has_ref: bool,
    variable: Variable,
    video_cfg: RenderVideoSettings,
    fps: float,
    width: int,
    height: int,
    num_frames: int,
    output_prefix: str,
    out_video: Path,
    on_progress: Callable[[int, str], None] | None = None,
) -> Path:
    client_id = uuid.uuid4().hex
    src_name = await _upload_media(client, base_url, input_chunk)
    mask_name = await _upload_media(client, base_url, mask_chunk)
    template = select_template(variable, has_ref=has_ref)
    ref_name = ""
    if has_ref and effective_ref is not None:
        ref_name = await _upload_media(client, base_url, effective_ref)

    params = build_workflow_params(
        source_name=src_name,
        mask_name=mask_name,
        reference_name=ref_name,
        variable=variable,
        video_cfg=video_cfg,
        fps=fps,
        width=width,
        height=height,
        num_frames=num_frames,
        output_prefix=output_prefix,
    )
    workflow = build_workflow_payload(template, params)
    # Prompt-only VACE edits must not inject a blank reference image into WanVideoVACEEncode
    if not has_ref and template == "wan22_vace_swap.json":
        vace_node = workflow.get("10")
        if isinstance(vace_node, dict) and isinstance(vace_node.get("inputs"), dict):
            vace_node["inputs"].pop("ref_images", None)
        workflow.pop("3", None)

    ws_url = f"{ws_base}/ws?clientId={client_id}"
    active_label = "ComfyUI"
    async with websockets.connect(ws_url, ping_interval=30, ping_timeout=60, max_size=None) as ws:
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
            if mtype == "executing" and mdata.get("prompt_id") == prompt_id:
                node_id = mdata.get("node")
                if node_id is None:
                    break
                node_info = workflow.get(str(node_id)) or {}
                active_label = (node_info.get("_meta") or {}).get("title") or node_info.get("class_type") or "ComfyUI"
            elif mtype == "progress" and mdata.get("prompt_id") == prompt_id:
                val = int(mdata.get("value", 0))
                mx = max(1, int(mdata.get("max", 1)))
                if on_progress:
                    on_progress(int(val / mx * 100), f"{active_label} ({val}/{mx})")
            elif mtype == "execution_interrupted" and mdata.get("prompt_id") == prompt_id:
                raise RuntimeError("ComfyUI execution was interrupted")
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

    target_h = {"480p": 480, "720p": 720, "1080p": 1080}.get(video_cfg.resolution, 720)
    src_w = int(video_meta.get("width") or 1280)
    src_h = int(video_meta.get("height") or 720)
    target_w = max(256, int(round((src_w / max(src_h, 1)) * target_h / 16)) * 16)
    target_h = max(256, (target_h // 16) * 16)

    # Wan 2.2 runs natively at 16 fps in <=77-frame windows (matching Animate's temporal window without looping).
    src_fps = float(video_meta.get("fps") or 24.0)
    comfy_fps = min(src_fps, 16.0)
    duration = float(video_meta.get("duration") or 4.0)
    max_chunk_frames = max(17, ((_env_int("VARCUT_COMFY_MAX_FRAMES", 77) - 1) // 4) * 4 + 1)
    total_target_frames = max(1, int(round(comfy_fps * duration)))

    has_ref = ref_image is not None and ref_image.exists()
    effective_ref = ref_image if has_ref else None
    cleanup_ref = False
    chosen_template = select_template(variable, has_ref=has_ref)
    if not has_ref and chosen_template == "wan22_animate_swap.json":
        from PIL import Image

        tmp_ref = out_video.parent / f"_blank_ref_{variable.id}.png"
        tmp_ref.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), (128, 128, 128)).save(tmp_ref)
        effective_ref = tmp_ref
        has_ref = True
        cleanup_ref = True

    work_dir = Path(tempfile.mkdtemp(prefix=f"_comfy_{variable.id}_", dir=out_video.parent))
    try:
        chunks: list[tuple[float, int]] = []
        offset_frames = 0
        while offset_frames < total_target_frames:
            remaining = total_target_frames - offset_frames
            # Wan requires 4k+1 frames >= 17; round up so we never drop tail frames (trimmed back during concat).
            n_frames = min(max_chunk_frames, max(17, ((remaining - 1 + 3) // 4) * 4 + 1))
            start_sec = offset_frames / max(comfy_fps, 1.0)
            chunks.append((start_sec, n_frames))
            offset_frames += max_chunk_frames
            if remaining <= max_chunk_frames:
                break

        chunk_outputs: list[Path] = []
        async with httpx.AsyncClient(timeout=300.0) as client:
            for c_idx, (start_sec, n_frames) in enumerate(chunks):
                src_chunk = work_dir / f"src_{c_idx}.mp4"
                mask_chunk = work_dir / f"mask_{c_idx}.mp4"
                out_chunk = work_dir / f"out_{c_idx}.mp4"
                _normalize_clip_for_comfyui(
                    input_video, src_chunk, width=target_w, height=target_h,
                    fps=comfy_fps, num_frames=n_frames, start_sec=start_sec, grayscale=False,
                )
                normalize_mask_for_comfyui(
                    mask_video, mask_chunk, width=target_w, height=target_h,
                    fps=comfy_fps, num_frames=n_frames, start_sec=start_sec,
                )
                actual_src = count_video_frames(src_chunk)
                actual_mask = count_video_frames(mask_chunk)
                min_frames = min(actual_src, actual_mask)
                if min_frames < 17:
                    raise RuntimeError(
                        f"Normalized chunk {c_idx + 1} has insufficient frames (src={actual_src}, mask={actual_mask})"
                    )
                aligned_n = ((min_frames - 1) // 4) * 4 + 1

                def _chunk_cb(pct: int, msg: str, idx: int = c_idx) -> None:
                    if on_progress:
                        overall = int(((idx + pct / 100.0) / max(len(chunks), 1)) * 100)
                        prefix = f"[Chunk {idx + 1}/{len(chunks)}] " if len(chunks) > 1 else ""
                        on_progress(overall, f"{prefix}{msg}")

                await _run_single_comfyui_chunk(
                    client=client,
                    base_url=base_url,
                    ws_base=ws_base,
                    input_chunk=src_chunk,
                    mask_chunk=mask_chunk,
                    effective_ref=effective_ref,
                    has_ref=has_ref,
                    variable=variable,
                    video_cfg=video_cfg,
                    fps=comfy_fps,
                    width=target_w,
                    height=target_h,
                    num_frames=aligned_n,
                    output_prefix=f"varcut_{variable.id}_{c_idx}",
                    out_video=out_chunk,
                    on_progress=_chunk_cb,
                )
                chunk_outputs.append(out_chunk)

        total_generated = sum(n for _, n in chunks)
        trim_to = total_target_frames if total_generated > total_target_frames else None
        _concat_videos(chunk_outputs, out_video, max_frames=trim_to)
        return out_video
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        if cleanup_ref and effective_ref and effective_ref.exists():
            effective_ref.unlink(missing_ok=True)
