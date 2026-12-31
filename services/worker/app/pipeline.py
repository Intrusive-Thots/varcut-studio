"""Async discovery & rendering orchestration pipeline for VarCut Studio."""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.adapters import audio_pipeline, cloud_video_client, comfyui_client, ffmpeg_utils, sam2_tracker, vision_discover
from app.config import ProviderConfigStore, Settings, resolve_provider
from app.models import (
    VARIABLE_COLORS,
    Job,
    RenderRequest,
    Variable,
    VariableEdit,
)
from app.store import JobStore


def _rel_url(path: Path, data_dir: Path) -> str:
    rel = path.resolve().relative_to(data_dir.resolve())
    return "/files/" + rel.as_posix()


def _data_path(url: str | None, data_dir: Path) -> Path | None:
    if not url or not url.startswith("/files/"):
        return None
    root = data_dir.resolve()
    p = (root / url.removeprefix("/files/")).resolve()
    if not p.is_relative_to(root):
        return None
    return p if p.exists() else None


async def run_discovery_task(
    job_id: str,
    requested_provider: str | None,
    store: JobStore,
    cfg_store: ProviderConfigStore,
    settings: Settings,
) -> None:
    try:
        job = store.get(job_id)
        if job is None:
            return
        job_dir = store.job_dir(job_id)
        video_path = _data_path(job.video.url, settings.data_dir)
        if video_path is None:
            raise FileNotFoundError("Source video missing on disk")

        cfg = cfg_store.get()
        provider = resolve_provider("vision", requested_provider, cfg)
        store.update_progress(
            job_id,
            status="discovering",
            stage="Detecting Variables",
            progress=15,
            message=f"Analyzing keyframes with {provider} vision provider...",
            log_line=f"Starting variable discovery (provider={provider})",
        )

        kf_dicts = [
            {
                "index": kf.index,
                "sec": kf.sec,
                "path": str(_data_path(kf.url, settings.data_dir)),
            }
            for kf in job.keyframes
            if _data_path(kf.url, settings.data_dir) is not None
        ]
        video_meta = job.video.model_dump()
        detected, note = await vision_discover.discover_variables(kf_dicts, video_meta, provider)

        store.update_progress(
            job_id,
            stage="Tracking Masks",
            progress=35,
            message=f"Found {len(detected)} variables. Propagating SAM 2.1 masks...",
            log_line=note,
        )

        masks_dir = job_dir / "masks"
        thumbs_dir = job_dir / "thumbs"
        variables: list[Variable] = []
        allow_sam2 = not bool(cfg.get("dry_run"))

        for idx, item in enumerate(detected, start=1):
            var_id = f"var_{idx}"
            color = VARIABLE_COLORS[(idx - 1) % len(VARIABLE_COLORS)]
            kf_idx = max(0, min(len(kf_dicts) - 1, int(item.get("keyframe_index", 0)))) if kf_dicts else 0
            first_sec = float(kf_dicts[kf_idx]["sec"]) if kf_dicts else 0.0
            box_2d = list(item["box_2d"])

            mask_mp4, overlay_mp4, resolved_box, tracker_backend = await asyncio.to_thread(
                sam2_tracker.track_variable,
                video_path,
                video_meta,
                var_id,
                color,
                masks_dir,
                box_2d,
                None,
                first_sec,
                allow_sam2,
            )

            thumb_url: str | None = None
            if kf_dicts:
                thumb_path = thumbs_dir / f"{var_id}.jpg"
                await asyncio.to_thread(
                    ffmpeg_utils.crop_thumbnail,
                    Path(kf_dicts[kf_idx]["path"]),
                    resolved_box,
                    thumb_path,
                )
                thumb_url = _rel_url(thumb_path, settings.data_dir)

            variables.append(
                Variable(
                    id=var_id,
                    label=item["label"],
                    category=item["category"],
                    color=color,
                    thumbnail_url=thumb_url,
                    first_seen_sec=first_sec,
                    box_2d=resolved_box,
                    mask_url=_rel_url(mask_mp4, settings.data_dir),
                    overlay_url=_rel_url(overlay_mp4, settings.data_dir),
                    source="auto",
                    edit=VariableEdit(),
                )
            )
            pct = 35 + int((idx / max(len(detected), 1)) * 60)
            store.update_progress(
                job_id,
                stage="Tracking Masks",
                progress=pct,
                message=f"Tracked {{{{{var_id}}}}} ({item['label']}) via {tracker_backend}",
                log_line=f"Tracked {var_id} ({item['label']}) [{tracker_backend}]",
            )

        job = store.get(job_id)
        if job is not None:
            job.variables = variables
            job.status = "ready"
            job.stage = "Ready"
            job.progress = 100
            job.message = f"Ready — {len(variables)} editable variables tracked."
            job.log.append(f"Discovery complete ({len(variables)} variables).")
            store.save(job)
    except Exception as exc:
        store.update_progress(
            job_id,
            status="error",
            stage="Error",
            message=f"Discovery failed: {exc}",
            error=str(exc),
            log_line=f"ERROR in discovery: {exc}",
        )


async def add_point_variable(
    job: Job,
    sec: float,
    x: float,
    y: float,
    label: str | None,
    category: str,
    store: JobStore,
    cfg_store: ProviderConfigStore,
    settings: Settings,
) -> Variable:
    job_dir = store.job_dir(job.id)
    video_path = _data_path(job.video.url, settings.data_dir)
    if video_path is None:
        raise FileNotFoundError("Source video missing on disk")

    existing_nums = [
        int(v.id.split("_")[1])
        for v in job.variables
        if v.id.startswith("var_") and v.id.split("_")[1].isdigit()
    ]
    next_num = (max(existing_nums) + 1) if existing_nums else (len(job.variables) + 1)
    var_id = f"var_{next_num}"
    color = VARIABLE_COLORS[(next_num - 1) % len(VARIABLE_COLORS)]
    cfg = cfg_store.get()
    allow_sam2 = not bool(cfg.get("dry_run"))

    mask_mp4, overlay_mp4, resolved_box, tracker_backend = await asyncio.to_thread(
        sam2_tracker.track_variable,
        video_path,
        job.video.model_dump(),
        var_id,
        color,
        job_dir / "masks",
        None,
        (x, y),
        sec,
        allow_sam2,
    )

    thumb_url: str | None = None
    if job.keyframes:
        nearest_kf = min(job.keyframes, key=lambda k: abs(k.sec - sec))
        kf_path = _data_path(nearest_kf.url, settings.data_dir)
        if kf_path:
            thumb_path = job_dir / "thumbs" / f"{var_id}.jpg"
            await asyncio.to_thread(ffmpeg_utils.crop_thumbnail, kf_path, resolved_box, thumb_path)
            thumb_url = _rel_url(thumb_path, settings.data_dir)

    var = Variable(
        id=var_id,
        label=(label or f"Point Selection #{next_num}").strip(),
        category=category,  # type: ignore[arg-type]
        color=color,
        thumbnail_url=thumb_url,
        first_seen_sec=round(sec, 2),
        box_2d=resolved_box,
        mask_url=_rel_url(mask_mp4, settings.data_dir),
        overlay_url=_rel_url(overlay_mp4, settings.data_dir),
        source="point",
        edit=VariableEdit(),
    )
    job.variables.append(var)
    job.log.append(f"Added point variable {var_id} at {sec:.2f}s ({x:.2f}, {y:.2f}) via {tracker_backend}.")
    store.save(job)
    return var


async def run_render_task(
    job_id: str,
    req: RenderRequest,
    store: JobStore,
    cfg_store: ProviderConfigStore,
    settings: Settings,
) -> None:
    try:
        job = store.get(job_id)
        if job is None:
            return

        job_dir = store.job_dir(job_id)
        render_dir = job_dir / "render"
        render_dir.mkdir(parents=True, exist_ok=True)
        source_video = _data_path(job.video.url, settings.data_dir)
        if source_video is None:
            raise FileNotFoundError("Source video missing on disk")

        cfg = cfg_store.get()
        req_video = req.providers.video if req.providers else None
        req_audio = req.providers.audio if req.providers else None
        video_provider = resolve_provider("video", req_video, cfg)
        audio_provider = resolve_provider("audio", req_audio, cfg)

        modified_vars = [v for v in job.variables if v.edit.action != "keep"]
        total_passes = max(1, len(modified_vars))

        store.update_progress(
            job_id,
            status="rendering",
            stage="Detecting Variables" if not job.variables else "Tracking Masks",
            progress=10,
            message=f"Preparing render pipeline ({video_provider} video, {audio_provider} audio)...",
            log_line=f"Render started: {len(modified_vars)} modified variable(s), video={video_provider}, audio={audio_provider}",
        )

        # Ensure every modified variable has a mask video on disk
        for v in modified_vars:
            if not _data_path(v.mask_url, settings.data_dir):
                m_mp4, o_mp4, rbox, _ = await asyncio.to_thread(
                    sam2_tracker.track_variable,
                    source_video,
                    job.video.model_dump(),
                    v.id,
                    v.color,
                    job_dir / "masks",
                    v.box_2d,
                    None,
                    v.first_seen_sec,
                    not bool(cfg.get("dry_run")),
                )
                v.mask_url = _rel_url(m_mp4, settings.data_dir)
                v.overlay_url = _rel_url(o_mp4, settings.data_dir)
                v.box_2d = rbox

        current_video = source_video

        if not modified_vars:
            store.update_progress(
                job_id,
                stage="Rendering Pass 1/1",
                progress=45,
                message="Applying global video settings...",
                log_line="No variable edits selected; applying global video settings.",
            )
            pass_out = render_dir / "pass_global.mp4"
            current_video = await asyncio.to_thread(ffmpeg_utils.apply_scene_restyle, current_video, req.video, pass_out)
        elif video_provider in ("fal", "runway"):
            store.update_progress(
                job_id,
                stage=f"Rendering Pass 1/{total_passes}",
                progress=25,
                message=f"Running cloud edit via {video_provider}...",
                log_line=f"Dispatching {len(modified_vars)} variable edits to {video_provider}.",
            )
            pass_out = render_dir / "pass_cloud.mp4"

            def _cb(pct: int, msg: str) -> None:
                mapped = 20 + int(pct * 0.55)
                store.update_progress(job_id, stage=f"Rendering Pass 1/1", progress=mapped, message=msg)

            if video_provider == "fal":
                current_video = await cloud_video_client.run_fal_edit(
                    current_video,
                    modified_vars,
                    req.video,
                    keep_audio=(req.audio.mode == "keep"),
                    out_video=pass_out,
                    data_dir=settings.data_dir,
                    on_progress=_cb,
                )
            else:
                current_video = await cloud_video_client.run_runway_aleph_edit(
                    current_video,
                    modified_vars,
                    req.video,
                    out_video=pass_out,
                    data_dir=settings.data_dir,
                    on_progress=_cb,
                )
        else:
            # Sequential per-variable pass: ComfyUI (Wan 2.2 VACE/Animate) or FFmpeg masked dry-run
            pass_video_meta = job.video.model_dump()
            for i, var in enumerate(modified_vars, start=1):
                if i > 1:
                    try:
                        pass_video_meta = await asyncio.to_thread(ffmpeg_utils.probe_video, current_video)
                    except Exception:
                        pass
                stage_label = f"Rendering Pass {i}/{total_passes}"
                base_pct = 20 + int(((i - 1) / total_passes) * 55)
                store.update_progress(
                    job_id,
                    stage=stage_label,
                    progress=base_pct,
                    message=f"Rendering {{{{{var.id}}}}} ({var.label}: {var.edit.action})...",
                    log_line=f"{stage_label}: {var.id} [{var.edit.action}] via {video_provider}",
                )
                mask_file = _data_path(var.mask_url, settings.data_dir)
                ref_file = _data_path(var.edit.reference_cutout_url or var.edit.reference_image_url, settings.data_dir)
                pass_out = render_dir / f"pass_{i}_{var.id}.mp4"

                if video_provider == "comfyui" and mask_file is not None:
                    try:
                        current_video = await comfyui_client.run_comfyui_pass(
                            current_video,
                            mask_file,
                            ref_file,
                            var,
                            req.video,
                            pass_video_meta,
                            pass_out,
                            on_progress=lambda p, m: store.update_progress(
                                job_id,
                                stage=stage_label,
                                progress=base_pct + int(p / total_passes * 0.5),
                                message=m,
                            ),
                        )
                        continue
                    except Exception as exc:
                        store.update_progress(
                            job_id,
                            log_line=f"ComfyUI pass failed ({exc}); falling back to FFmpeg masked pass.",
                        )

                current_video = await asyncio.to_thread(
                    ffmpeg_utils.apply_fallback_visual_pass,
                    current_video,
                    mask_file,
                    var,
                    req.video,
                    pass_out,
                    settings.data_dir,
                )

            if req.video.scene_prompt.strip():
                restyle_out = render_dir / "pass_restyle.mp4"
                current_video = await asyncio.to_thread(
                    ffmpeg_utils.apply_scene_restyle, current_video, req.video, restyle_out
                )

        # Stage: Processing Audio
        store.update_progress(
            job_id,
            stage="Processing Audio",
            progress=80,
            message="Processing audio stems & voice studio...",
            log_line=f"Audio pipeline mode={req.audio.mode}, provider={audio_provider}",
        )
        final_audio = await audio_pipeline.process_job_audio(
            job,
            req.audio,
            audio_provider,
            job_dir,
            settings.data_dir,
            log_cb=lambda msg: store.update_progress(job_id, log_line=msg),
        )

        # Stage: Muxing Final MP4
        store.update_progress(
            job_id,
            stage="Muxing Final MP4",
            progress=92,
            message="Muxing H.264 video & AAC audio into final.mp4...",
        )
        final_mp4 = job_dir / "final.mp4"
        await asyncio.to_thread(ffmpeg_utils.mux_video_audio, current_video, final_audio, final_mp4)

        job = store.get(job_id)
        if job is not None:
            job.output_url = _rel_url(final_mp4, settings.data_dir)
            job.status = "done"
            job.stage = "Done"
            job.progress = 100
            job.message = "Render complete! Split-screen compare and MP4 download ready."
            job.log.append("Render completed -> final.mp4")
            store.save(job)
    except Exception as exc:
        store.update_progress(
            job_id,
            status="error",
            stage="Error",
            message=f"Render failed: {exc}",
            error=str(exc),
            log_line=f"ERROR in render: {exc}",
        )
