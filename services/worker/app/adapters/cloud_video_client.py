"""Cloud Video Editing clients: fal.ai (Kling O1 Edit) and Runway Aleph 2.0 (`aleph2`)."""
from __future__ import annotations

import asyncio
import base64
import mimetypes
from pathlib import Path
from typing import Any, Callable

import httpx

from app.config import key, settings
from app.models import RenderVideoSettings, Variable

FAL_REST_URL = "https://rest.fal.ai"
RUNWAY_API_URL = "https://api.dev.runwayml.com"
RUNWAY_DATA_URI_MAX_BYTES = 4_500_000  # Runway inline data URIs cap at 5 MB; use /v1/uploads above 4.5 MB


def _resolve_ref_path(var: Variable, data_dir: Path) -> Path | None:
    root = data_dir.resolve()
    for candidate in (var.edit.reference_cutout_url, var.edit.reference_image_url):
        if candidate and candidate.startswith("/files/"):
            p = (root / candidate.removeprefix("/files/")).resolve()
            if p.is_relative_to(root) and p.exists():
                return p
    return None


def build_cloud_edit_prompt(
    modified_vars: list[Variable],
    scene_prompt: str,
    motion_strength: float,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Build natural-language @Video1 + @ElementN / @ImageN prompt & reference lists."""
    clauses: list[str] = []
    elements_paths: list[Path] = []
    image_paths: list[Path] = []
    timed_refs: list[tuple[float, Path]] = []

    for var in modified_vars:
        action = var.edit.action
        target = (var.edit.prompt or "").strip()
        ref_path = _resolve_ref_path(var, data_dir) if data_dir else None
        total_refs = len(elements_paths) + len(image_paths)

        if action == "remove":
            clauses.append(f"Remove the {var.label} seamlessly and fill the background naturally.")
        elif action == "replace_image" and ref_path is not None and total_refs < 4:
            timed_refs.append((float(var.first_seen_sec), ref_path))
            if var.category in ("character", "object"):
                elements_paths.append(ref_path)
                tag = f"@Element{len(elements_paths)}"
                desc = f" ({target})" if target else ""
                clauses.append(f"Replace the {var.label} in @Video1 with {tag}{desc}, preserving exact motion and lighting.")
            else:
                image_paths.append(ref_path)
                tag = f"@Image{len(image_paths)}"
                desc = f" ({target})" if target else ""
                clauses.append(f"Restyle the {var.label} in @Video1 using {tag}{desc}.")
        elif action == "swap_texture":
            if ref_path is not None and total_refs < 4:
                timed_refs.append((float(var.first_seen_sec), ref_path))
                image_paths.append(ref_path)
                tag = f"@Image{len(image_paths)}"
                clauses.append(
                    f"Change the {var.label} texture/outfit in @Video1 to match {tag} {target}".strip() + "."
                )
            else:
                clauses.append(f"Change the {var.label} outfit/texture in @Video1 to {target or 'updated style'}.")
        elif action == "replace_prompt":
            if ref_path is not None and total_refs < 4:
                timed_refs.append((float(var.first_seen_sec), ref_path))
                elements_paths.append(ref_path)
                tag = f"@Element{len(elements_paths)}"
                clauses.append(f"Transform the {var.label} in @Video1 into {tag} ({target or var.label}).")
            else:
                clauses.append(f"Replace the {var.label} in @Video1 with {target or 'a stylized replacement'}.")

    if scene_prompt.strip():
        clauses.append(f"Environment & lighting restyle: {scene_prompt.strip()}.")

    clauses.append(
        f"Preserve original @Video1 camera trajectory and subject motion structure (motion adherence {motion_strength:.2f})."
    )
    prompt = " ".join(clauses).strip()
    if not prompt:
        prompt = "Enhance visual coherence of @Video1 while preserving original motion."

    return {
        "prompt": prompt[:2400],
        "elements_paths": elements_paths,
        "image_paths": image_paths,
        "timed_refs": timed_refs,
    }


async def _upload_to_fal_cdn(client: httpx.AsyncClient, fal_key: str, file_path: Path) -> str:
    """Upload media via fal's verified GCS storage initiate endpoint (`fal_client._async_upload_via_storage`)."""
    content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
    init_resp = await client.post(
        f"{FAL_REST_URL}/storage/upload/initiate?storage_type=gcs",
        headers={"Authorization": f"Key {fal_key}", "Content-Type": "application/json"},
        json={"file_name": file_path.name, "content_type": content_type},
    )
    init_resp.raise_for_status()
    data = init_resp.json()
    upload_url = data["upload_url"]
    file_url = data["file_url"]
    put_resp = await client.put(
        upload_url,
        headers={"Content-Type": content_type},
        content=file_path.read_bytes(),
    )
    put_resp.raise_for_status()
    return str(file_url)


async def run_fal_edit(
    input_video: Path,
    modified_vars: list[Variable],
    video_cfg: RenderVideoSettings,
    keep_audio: bool,
    out_video: Path,
    data_dir: Path,
    on_progress: Callable[[int, str], None] | None = None,
) -> Path:
    fal_key = key("FAL_KEY")
    if not fal_key:
        raise RuntimeError("FAL_KEY is not configured")

    plan = build_cloud_edit_prompt(
        modified_vars, video_cfg.scene_prompt, video_cfg.motion_strength, data_dir=data_dir
    )

    async with httpx.AsyncClient(timeout=180.0) as client:
        if on_progress:
            on_progress(15, "Uploading source video & references to fal storage...")
        video_url = await _upload_to_fal_cdn(client, fal_key, input_video)

        elements_payload: list[dict[str, Any]] = []
        for ep in plan["elements_paths"]:
            u = await _upload_to_fal_cdn(client, fal_key, ep)
            elements_payload.append({"frontal_image_url": u, "reference_image_urls": [u]})

        image_urls: list[str] = []
        for ip in plan["image_paths"]:
            image_urls.append(await _upload_to_fal_cdn(client, fal_key, ip))

        body: dict[str, Any] = {
            "prompt": plan["prompt"],
            "video_url": video_url,
            "keep_audio": bool(keep_audio),
        }
        if elements_payload:
            body["elements"] = elements_payload
        if image_urls:
            body["image_urls"] = image_urls

        submit_url = f"https://queue.fal.run/{settings.fal_model}"
        headers = {"Authorization": f"Key {fal_key}", "Content-Type": "application/json"}
        sub_resp = await client.post(submit_url, headers=headers, json=body)
        sub_resp.raise_for_status()
        queued = sub_resp.json()
        status_url = queued["status_url"]
        response_url = queued["response_url"]

        if on_progress:
            on_progress(35, f"Queued on {settings.fal_model}...")

        for step in range(180):
            await asyncio.sleep(2.0)
            st = await client.get(status_url, headers={"Authorization": f"Key {fal_key}"})
            st.raise_for_status()
            sdata = st.json()
            state = sdata.get("status")
            if state == "COMPLETED":
                break
            if state in ("FAILED", "CANCELLED"):
                raise RuntimeError(f"fal.ai job failed: {sdata}")
            if on_progress:
                pct = min(90, 35 + step)
                on_progress(pct, f"fal.ai processing ({state or 'IN_PROGRESS'})...")
        else:
            raise TimeoutError("Timed out waiting for fal.ai video edit")

        res_resp = await client.get(response_url, headers={"Authorization": f"Key {fal_key}"})
        res_resp.raise_for_status()
        res_json = res_resp.json()
        out_url = (res_json.get("video") or {}).get("url")
        if not out_url:
            raise RuntimeError(f"fal.ai response missing video.url: {res_json}")

        dl = await client.get(out_url)
        dl.raise_for_status()
        out_video.parent.mkdir(parents=True, exist_ok=True)
        out_video.write_bytes(dl.content)
        return out_video


async def _runway_media_uri(
    client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    file_path: Path,
    default_mime: str,
) -> str:
    """Encode small assets as data URIs or upload >4.5 MB files via Runway `/v1/uploads` ephemeral storage."""
    mime = mimetypes.guess_type(str(file_path))[0] or default_mime
    raw = file_path.read_bytes()
    if len(raw) <= RUNWAY_DATA_URI_MAX_BYTES:
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{b64}"

    init = await client.post(
        f"{RUNWAY_API_URL}/v1/uploads",
        headers=auth_headers,
        json={"filename": file_path.name, "type": "ephemeral"},
    )
    init.raise_for_status()
    placeholder = init.json()
    upload_url = placeholder["uploadUrl"]
    fields = dict(placeholder.get("fields") or {})
    up = await client.post(
        upload_url,
        data=fields,
        files={"file": (file_path.name, raw, mime)},
    )
    up.raise_for_status()
    return str(placeholder["runwayUri"])


async def run_runway_aleph_edit(
    input_video: Path,
    modified_vars: list[Variable],
    video_cfg: RenderVideoSettings,
    out_video: Path,
    data_dir: Path,
    on_progress: Callable[[int, str], None] | None = None,
) -> Path:
    secret = key("RUNWAY_API_SECRET") or key("RUNWAYML_API_SECRET")
    if not secret:
        raise RuntimeError("RUNWAY_API_SECRET is not configured")

    plan = build_cloud_edit_prompt(
        modified_vars, video_cfg.scene_prompt, video_cfg.motion_strength, data_dir=data_dir
    )
    headers = {
        "Authorization": f"Bearer {secret}",
        "X-Runway-Version": "2024-11-06",
        "Content-Type": "application/json",
    }
    model_name = settings.runway_model

    async with httpx.AsyncClient(timeout=180.0) as client:
        if on_progress:
            on_progress(15, f"Preparing video & references for Runway ({model_name})...")
        video_uri = await _runway_media_uri(client, headers, input_video, "video/mp4")

        payload: dict[str, Any] = {
            "model": model_name,
            "videoUri": video_uri,
            "promptText": plan["prompt"][:1000],
            "seed": int(video_cfg.seed),
        }

        if model_name == "aleph2":
            # Verified against `runwayml.types.VideoToVideoCreateParams.Variant0` (`aleph2`):
            # guidance images are passed via `keyframes` (up to 5 timed entries).
            keyframes: list[dict[str, Any]] = []
            for sec, ref_path in plan["timed_refs"][:5]:
                uri = await _runway_media_uri(client, headers, ref_path, "image/png")
                keyframes.append({"seconds": max(0.0, round(sec, 2)), "uri": uri})
            if keyframes:
                payload["keyframes"] = keyframes
        else:
            # Compatibility with `gen4_aleph` / reference-based Runway models
            references: list[dict[str, str]] = []
            for p in [*plan["elements_paths"], *plan["image_paths"]][:3]:
                uri = await _runway_media_uri(client, headers, p, "image/png")
                references.append({"type": "image", "uri": uri})
            if references:
                payload["references"] = references
            ratio_map = {"480p": "1280:720", "720p": "1280:720", "1080p": "1920:1080"}
            payload["ratio"] = ratio_map.get(video_cfg.resolution, "1280:720")

        if on_progress:
            on_progress(25, f"Submitting video edit to Runway ({model_name})...")
        resp = await client.post(f"{RUNWAY_API_URL}/v1/video_to_video", headers=headers, json=payload)
        resp.raise_for_status()
        task_id = resp.json()["id"]

        for step in range(180):
            await asyncio.sleep(2.0)
            poll = await client.get(f"{RUNWAY_API_URL}/v1/tasks/{task_id}", headers=headers)
            poll.raise_for_status()
            pdata = poll.json()
            status = pdata.get("status")
            if status == "SUCCEEDED":
                out_urls = pdata.get("output") or []
                if not out_urls:
                    raise RuntimeError("Runway task succeeded without output URL")
                dl = await client.get(out_urls[0])
                dl.raise_for_status()
                out_video.parent.mkdir(parents=True, exist_ok=True)
                out_video.write_bytes(dl.content)
                return out_video
            if status in ("FAILED", "CANCELLED"):
                raise RuntimeError(f"Runway task failed: {pdata}")
            if on_progress:
                on_progress(min(90, 30 + step), f"Runway processing ({status})...")

        raise TimeoutError("Timed out waiting for Runway task")
