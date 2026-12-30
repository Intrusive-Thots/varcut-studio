"""Automatic Variable Discovery across video keyframes (Gemini 2.5 Flash / Qwen2.5-VL / Pixel Fallback)."""
from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

from app.config import key, settings

VALID_CATEGORIES = {"character", "object", "wardrobe", "background"}


def build_discovery_prompt() -> str:
    return (
        "Analyze these video keyframes (1 fps) and detect the primary editable visual variables "
        "(characters, animals, props/objects, notable wardrobe/clothing items, and background/environment). "
        "Return a JSON array of 2 to 6 objects with keys:\n"
        '  - "label": concise descriptive name (e.g. "Man in Green Cloak", "Glowing Crate", "Neon Alleyway")\n'
        '  - "category": one of "character", "object", "wardrobe", "background"\n'
        '  - "keyframe_index": 0-based integer index of the best keyframe showing this entity\n'
        '  - "box_2d": [ymin, xmin, ymax, xmax] normalized 0..1000 integers\n'
        "Respond with valid JSON only."
    )


def _normalize_box(box: list[int | float]) -> list[int]:
    if len(box) != 4:
        return [100, 100, 900, 900]
    ymin, xmin, ymax, xmax = [int(round(max(0, min(1000, float(v))))) for v in box]
    if ymax <= ymin + 10:
        ymax = min(1000, ymin + 100)
    if xmax <= xmin + 10:
        xmax = min(1000, xmin + 100)
    return [ymin, xmin, ymax, xmax]


def _extract_json_array(raw: str) -> list[dict]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    raw_cleaned = cleaned
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    candidate = cleaned[start : end + 1] if (start != -1 and end > start) else cleaned
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        # Recover complete top-level JSON objects from the full text if the VLM truncated the trailing array.
        recovered: list[dict] = []
        for match in re.finditer(r"\{[^{}]*\}", raw_cleaned):
            try:
                obj = json.loads(match.group(0))
                if isinstance(obj, dict) and "label" in obj:
                    recovered.append(obj)
            except json.JSONDecodeError:
                continue
        parsed = recovered
    if isinstance(parsed, dict):
        parsed = parsed.get("variables") or parsed.get("entities") or []
    if not isinstance(parsed, list):
        return []
    out: list[dict] = []
    for item in parsed[:8]:
        if not isinstance(item, dict):
            continue
        cat = str(item.get("category", "object")).lower().strip()
        if cat not in VALID_CATEGORIES:
            cat = "object"
        out.append(
            {
                "label": str(item.get("label") or "Detected Variable")[:60],
                "category": cat,
                "keyframe_index": int(item.get("keyframe_index", 0) or 0),
                "box_2d": _normalize_box(item.get("box_2d", [100, 100, 900, 900])),
            }
        )
    return out


async def discover_with_gemini(keyframes: list[dict], video_meta: dict) -> list[dict]:
    api_key = key("GEMINI_API_KEY") or key("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    sampled = keyframes[:8]
    parts: list[dict] = [{"text": build_discovery_prompt()}]
    for kf in sampled:
        img_bytes = Path(kf["path"]).read_bytes()
        parts.append({"text": f"Keyframe index={kf['index']} sec={kf['sec']}"})
        parts.append(
            {
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(img_bytes).decode("ascii"),
                }
            }
        )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
        },
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()

    text = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "[]")
    )
    items = _extract_json_array(text)
    if not items:
        raise RuntimeError("Gemini returned empty variable list")
    return items


def _categorize_label(label: str) -> str:
    low = label.lower()
    if any(w in low for w in ("person", "man", "woman", "boy", "girl", "human", "face", "dog", "cat", "animal", "character")):
        return "character"
    if any(w in low for w in ("shirt", "cloak", "coat", "dress", "jacket", "hat", "helmet", "armor", "clothing", "outfit", "shoe")):
        return "wardrobe"
    if any(w in low for w in ("sky", "wall", "floor", "room", "street", "building", "tree", "background", "landscape")):
        return "background"
    return "object"


def _transformers_dtype_kwarg(vlm_dtype):
    """Use `dtype` on transformers >= 4.56 and `torch_dtype` on older releases."""
    try:
        import transformers  # type: ignore

        parts = str(getattr(transformers, "__version__", "0.0")).split(".")[:2]
        major, minor = int(parts[0]), int("".join(ch for ch in parts[1] if ch.isdigit()) or 0)
        if (major, minor) >= (4, 56):
            return {"dtype": vlm_dtype}
    except Exception:
        pass
    return {"torch_dtype": vlm_dtype}


def _release_device_cache(torch_mod, device: str) -> None:
    if device == "xpu" and hasattr(torch_mod, "xpu"):
        torch_mod.xpu.empty_cache()
    elif device == "cuda":
        torch_mod.cuda.empty_cache()


def _run_local_vlm_sync(keyframes: list[dict]) -> list[dict]:
    import torch
    from transformers import AutoModelForCausalLM, AutoModelForImageTextToText, AutoProcessor  # type: ignore

    model_id = settings.local_vlm
    local_dir = settings.models_dir / "vlm" / Path(model_id).name
    source = str(local_dir) if (local_dir / "config.json").exists() else model_id
    device = "cuda" if torch.cuda.is_available() else ("xpu" if hasattr(torch, "xpu") and torch.xpu.is_available() else "cpu")
    use_low_prec = device in ("cuda", "xpu")
    vlm_dtype = torch.float16 if device == "xpu" else (torch.bfloat16 if device == "cuda" else torch.float32)
    dtype_kwarg = _transformers_dtype_kwarg(vlm_dtype)

    first_img = Image.open(keyframes[0]["path"]).convert("RGB")
    max_dim = 448 if device == "xpu" else 640
    if max(first_img.size) > max_dim:
        first_img = first_img.copy()
        first_img.thumbnail((max_dim, max_dim), Image.BILINEAR)

    if "florence" in model_id.lower():
        processor = AutoProcessor.from_pretrained(source, trust_remote_code=True)
        model = AutoModelForCausalLM.from_pretrained(
            source,
            low_cpu_mem_usage=True,
            trust_remote_code=True,
            **dtype_kwarg,
        ).to(device).eval()
        try:
            task = "<OD>"
            inputs = processor(text=task, images=first_img, return_tensors="pt").to(
                device, vlm_dtype if use_low_prec else torch.float32
            )
            with torch.inference_mode():
                out_ids = model.generate(
                    input_ids=inputs["input_ids"],
                    pixel_values=inputs["pixel_values"],
                    max_new_tokens=256,
                    num_beams=2,
                )
            decoded = processor.batch_decode(out_ids, skip_special_tokens=False)[0]
            parsed = processor.post_process_generation(decoded, task=task, image_size=first_img.size).get(task, {})
            w, h = first_img.size
            items: list[dict] = []
            for bbox, lbl in zip(parsed.get("bboxes", [])[:6], parsed.get("labels", [])[:6]):
                x0, y0, x1, y1 = bbox
                items.append(
                    {
                        "label": str(lbl or "Detected Object").title()[:60],
                        "category": _categorize_label(str(lbl)),
                        "keyframe_index": 0,
                        "box_2d": _normalize_box([y0 / h * 1000, x0 / w * 1000, y1 / h * 1000, x1 / w * 1000]),
                    }
                )
            return items
        finally:
            del model
            _release_device_cache(torch, device)

    # Qwen2VLImageProcessor reads min_pixels/max_pixels directly (size dict is overridden by preprocessor_config.json)
    proc_kwargs = {"min_pixels": 128 * 28 * 28, "max_pixels": 384 * 28 * 28} if device == "xpu" else {}
    processor = AutoProcessor.from_pretrained(source, **proc_kwargs)
    model_kwargs = {
        "low_cpu_mem_usage": True,
        "device_map": "auto" if device == "cuda" else None,
        **dtype_kwarg,
    }
    if device == "xpu":
        model_kwargs["attn_implementation"] = "sdpa"
    model = AutoModelForImageTextToText.from_pretrained(source, **model_kwargs)
    if device != "cuda":
        model = model.to(device).eval()
    try:
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": first_img},
                    {"type": "text", "text": build_discovery_prompt()},
                ],
            }
        ]
        text_prompt = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = processor(text=[text_prompt], images=[first_img], padding=True, return_tensors="pt").to(model.device)
        with torch.inference_mode():
            out_ids = model.generate(**inputs, max_new_tokens=256, do_sample=False)
        gen_ids = out_ids[:, inputs.input_ids.shape[1] :]
        decoded = processor.batch_decode(gen_ids, skip_special_tokens=True)[0]
        return _extract_json_array(decoded)
    finally:
        # Release VLM VRAM before SAM 2.1 / ComfyUI run on the same GPU
        del model
        _release_device_cache(torch, device)


async def discover_with_local_vlm(keyframes: list[dict], video_meta: dict) -> list[dict]:
    if not keyframes:
        return []
    items = await asyncio.to_thread(_run_local_vlm_sync, keyframes)
    if not items:
        raise RuntimeError("Local VLM returned no variables")
    return items


def discover_mock_from_pixels(keyframes: list[dict], video_meta: dict) -> list[dict]:
    """Deterministic pixel-salience variable discovery when running offline/dry-run."""
    if not keyframes:
        return [
            {
                "label": "Primary Subject",
                "category": "character",
                "keyframe_index": 0,
                "box_2d": [180, 200, 820, 520],
            },
            {
                "label": "Background Scene",
                "category": "background",
                "keyframe_index": 0,
                "box_2d": [0, 0, 1000, 1000],
            },
        ]

    kf_path = Path(keyframes[min(1, len(keyframes) - 1)]["path"])
    with Image.open(kf_path) as im:
        small = im.convert("RGB").resize((160, 90))
        arr = np.array(small, dtype=np.float32)

    # Estimate background color from outer border pixels
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    bg_color = np.median(border, axis=0)
    dist = np.linalg.norm(arr - bg_color, axis=2)
    salient = dist > max(22.0, float(np.percentile(dist, 72)))

    h, w = salient.shape
    mid_x = w // 2
    left_mask = salient[:, :mid_x]
    right_mask = salient[:, mid_x:]

    results: list[dict] = []

    def _bbox_from_slice(mask_slice: np.ndarray, x_offset: int) -> list[int] | None:
        ys, xs = np.where(mask_slice)
        if len(ys) < 18:
            return None
        ymin = int((ys.min() / h) * 1000)
        ymax = int(((ys.max() + 1) / h) * 1000)
        xmin = int(((xs.min() + x_offset) / w) * 1000)
        xmax = int(((xs.max() + 1 + x_offset) / w) * 1000)
        return _normalize_box([ymin, xmin, ymax, xmax])

    left_box = _bbox_from_slice(left_mask, 0) or [170, 180, 800, 440]
    right_box = _bbox_from_slice(right_mask, mid_x) or [480, 580, 790, 810]

    # Primary character / subject + wardrobe sub-region
    results.append(
        {
            "label": "Primary Subject",
            "category": "character",
            "keyframe_index": min(1, len(keyframes) - 1),
            "box_2d": left_box,
        }
    )

    wardrobe_top = left_box[0] + int((left_box[2] - left_box[0]) * 0.25)
    results.append(
        {
            "label": "Subject Cloak / Outfit",
            "category": "wardrobe",
            "keyframe_index": min(1, len(keyframes) - 1),
            "box_2d": _normalize_box([wardrobe_top, left_box[1], left_box[2], left_box[3]]),
        }
    )

    results.append(
        {
            "label": "Foreground Prop",
            "category": "object",
            "keyframe_index": 0,
            "box_2d": right_box,
        }
    )
    results.append(
        {
            "label": "Studio Environment",
            "category": "background",
            "keyframe_index": 0,
            "box_2d": [0, 0, 1000, 1000],
        }
    )
    return results


async def discover_variables(
    keyframes: list[dict],
    video_meta: dict,
    provider: str,
) -> tuple[list[dict], str]:
    """Return (variables_raw, log_note)."""
    if provider == "cloud":
        try:
            items = await discover_with_gemini(keyframes, video_meta)
            return items, f"Discovered {len(items)} variables via Gemini ({settings.gemini_model})."
        except Exception as exc:
            fallback = discover_mock_from_pixels(keyframes, video_meta)
            return fallback, f"Gemini discovery failed ({exc}); fell back to pixel-salience detector."
    if provider == "local":
        try:
            items = await discover_with_local_vlm(keyframes, video_meta)
            return items, f"Discovered {len(items)} variables via local VLM ({settings.local_vlm})."
        except Exception as exc:
            fallback = discover_mock_from_pixels(keyframes, video_meta)
            return fallback, f"Local VLM unavailable ({exc}); fell back to pixel-salience detector."

    items = discover_mock_from_pixels(keyframes, video_meta)
    return items, f"Discovered {len(items)} variables via pixel-salience analyzer (dry-run/mock)."
