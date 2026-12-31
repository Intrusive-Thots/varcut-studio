"""FastAPI application for VarCut Studio worker."""
from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app import pipeline
from app.adapters import audio_pipeline, ffmpeg_utils
from app.config import (
    ProviderConfigStore,
    Settings,
    comfyui_reachable,
    detect_gpu,
    has_ffmpeg,
    keys_present,
    module_available,
    settings as default_settings,
)
from app.models import (
    AddPointVariableRequest,
    DiscoverRequest,
    Health,
    HealthKeys,
    HealthLocalModels,
    Job,
    Keyframe,
    PatchVariableRequest,
    ProviderConfig,
    ProviderConfigPatch,
    RenderRequest,
    TranscriptSegment,
    Variable,
    VideoMeta,
)
from app.store import JobStore


def _rel_url(path: Path, data_dir: Path) -> str:
    return "/files/" + path.resolve().relative_to(data_dir.resolve()).as_posix()


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    cfg_settings = custom_settings or default_settings
    cfg_settings.data_dir.mkdir(parents=True, exist_ok=True)
    cfg_settings.jobs_dir.mkdir(parents=True, exist_ok=True)

    store = JobStore(cfg_settings.jobs_dir)
    cfg_store = ProviderConfigStore(cfg_settings)

    app = FastAPI(title="VarCut Studio Worker", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg_settings.cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Keep strong references to background tasks and prevent duplicate concurrent job runs
    background_tasks_set: set[asyncio.Task[None]] = set()
    active_job_tasks: dict[tuple[str, str], asyncio.Task[None]] = {}

    def _spawn(coro, key: tuple[str, str] | None = None) -> asyncio.Task[None]:
        task = asyncio.create_task(coro)
        background_tasks_set.add(task)
        task.add_done_callback(background_tasks_set.discard)
        if key is not None:
            active_job_tasks[key] = task

            def _clear(_t: asyncio.Task[None]) -> None:
                if active_job_tasks.get(key) is task:
                    active_job_tasks.pop(key, None)

            task.add_done_callback(_clear)
        return task

    def _require_job(job_id: str) -> Job:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
        return job

    def _ingest_video_sync(job_id: str, video_path: Path, filename: str) -> Job:
        job_dir = store.job_dir(job_id)
        meta = ffmpeg_utils.probe_video(video_path)
        kf_dir = job_dir / "keyframes"
        raw_kfs = ffmpeg_utils.extract_keyframes(video_path, kf_dir, fps=1.0)
        keyframes = [
            Keyframe(index=k["index"], sec=k["sec"], url=_rel_url(Path(k["path"]), cfg_settings.data_dir))
            for k in raw_kfs
        ]
        audio_path = job_dir / "audio.wav"
        has_wav = ffmpeg_utils.extract_audio(video_path, audio_path) if meta["has_audio"] else False
        audio_url = _rel_url(audio_path, cfg_settings.data_dir) if has_wav else None

        job = Job(
            id=job_id,
            created_at=datetime.now(timezone.utc).isoformat(),
            status="uploaded",
            stage="Uploaded",
            progress=0,
            message="Video ingested. Ready to discover variables.",
            log=[f"Ingested {filename} ({meta['width']}x{meta['height']}, {meta['duration']}s, {len(keyframes)} keyframes)."],
            video=VideoMeta(
                filename=filename,
                url=_rel_url(video_path, cfg_settings.data_dir),
                width=meta["width"],
                height=meta["height"],
                fps=meta["fps"],
                duration=meta["duration"],
                has_audio=bool(meta["has_audio"]),
            ),
            keyframes=keyframes,
            audio_url=audio_url,
        )
        return store.create(job)

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        return Health(
            ok=True,
            version="0.1.0",
            ffmpeg=has_ffmpeg(),
            comfyui_online=comfyui_reachable(cfg_settings.comfyui_url),
            gpu=detect_gpu(),
            keys=HealthKeys(**keys_present()),
            local_models=HealthLocalModels(
                torch=module_available("torch"),
                transformers=module_available("transformers"),
                sam2=module_available("sam2"),
                faster_whisper=module_available("faster_whisper"),
                demucs=module_available("demucs"),
                kokoro=module_available("kokoro"),
            ),
            config=ProviderConfig(**cfg_store.get()),
        )

    @app.get("/config", response_model=ProviderConfig)
    async def get_config() -> ProviderConfig:
        return ProviderConfig(**cfg_store.get())

    @app.put("/config", response_model=ProviderConfig)
    async def update_config(patch: ProviderConfigPatch) -> ProviderConfig:
        try:
            updated = cfg_store.update(patch.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return ProviderConfig(**updated)

    @app.post("/jobs/upload", response_model=Job)
    async def upload_job(file: UploadFile = File(...)) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job_dir = store.job_dir(job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(file.filename or "source.mp4").suffix.lower() or ".mp4"
        if suffix not in {".mp4", ".mov", ".webm", ".mkv", ".m4v"}:
            suffix = ".mp4"
        dest = job_dir / f"source{suffix}"
        max_bytes = max(1, int(cfg_settings.max_upload_mb)) * 1024 * 1024
        total_written = 0
        try:
            with dest.open("wb") as fh:
                while chunk := await file.read(1024 * 1024):
                    total_written += len(chunk)
                    if total_written > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"File exceeds maximum upload size ({cfg_settings.max_upload_mb} MB)",
                        )
                    fh.write(chunk)
            if total_written == 0:
                raise HTTPException(status_code=400, detail="Uploaded file is empty")
        except HTTPException:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        try:
            return await asyncio.to_thread(_ingest_video_sync, job_id, dest, file.filename or f"source{suffix}")
        except Exception as exc:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise HTTPException(
                status_code=400,
                detail="Invalid or unreadable video file. Upload a valid MP4, MOV, WebM, MKV, or M4V clip.",
            ) from exc

    @app.post("/jobs/sample", response_model=Job)
    async def create_sample_job() -> Job:
        job_id = uuid.uuid4().hex[:12]
        job_dir = store.job_dir(job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        dest = job_dir / "source.mp4"
        await asyncio.to_thread(ffmpeg_utils.generate_sample_video, dest, 4.0)
        return await asyncio.to_thread(_ingest_video_sync, job_id, dest, "varcut_demo_clip.mp4")

    @app.get("/jobs", response_model=list[Job])
    async def list_jobs() -> list[Job]:
        return store.list_all()

    @app.get("/jobs/{job_id}", response_model=Job)
    async def get_job(job_id: str) -> Job:
        return _require_job(job_id)

    @app.post("/jobs/{job_id}/discover", response_model=Job)
    async def discover_job(job_id: str, body: DiscoverRequest | None = None) -> Job:
        existing = _require_job(job_id)
        running = active_job_tasks.get(("discover", job_id))
        if running and not running.done():
            return existing
        job = store.update_progress(
            job_id,
            status="discovering",
            stage="Detecting Variables",
            progress=5,
            message="Starting automatic variable discovery...",
            error=None,
        )
        req_provider = body.provider if body else None
        _spawn(
            pipeline.run_discovery_task(job_id, req_provider, store, cfg_store, cfg_settings),
            key=("discover", job_id),
        )
        return job

    @app.post("/jobs/{job_id}/add-point-variable", response_model=Variable)
    async def add_point_var(job_id: str, body: AddPointVariableRequest) -> Variable:
        job = _require_job(job_id)
        return await pipeline.add_point_variable(
            job=job,
            sec=body.sec,
            x=body.x,
            y=body.y,
            label=body.label,
            category=body.category,
            store=store,
            cfg_store=cfg_store,
            settings=cfg_settings,
        )

    @app.patch("/jobs/{job_id}/variables/{var_id}", response_model=Variable)
    async def patch_variable(job_id: str, var_id: str, body: PatchVariableRequest) -> Variable:
        job = _require_job(job_id)
        target = next((v for v in job.variables if v.id == var_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Variable {var_id} not found")
        if body.label is not None:
            target.label = body.label.strip() or target.label
        if body.category is not None:
            target.category = body.category
        if body.edit is not None:
            patch_dict = body.edit.model_dump(exclude_none=True)
            for k, val in patch_dict.items():
                setattr(target.edit, k, val)
        store.save(job)
        return target

    @app.delete("/jobs/{job_id}/variables/{var_id}")
    async def delete_variable(job_id: str, var_id: str) -> dict[str, bool]:
        job = _require_job(job_id)
        before = len(job.variables)
        job.variables = [v for v in job.variables if v.id != var_id]
        if len(job.variables) == before:
            raise HTTPException(status_code=404, detail=f"Variable {var_id} not found")
        store.save(job)
        return {"ok": True}

    @app.post("/jobs/{job_id}/variables/{var_id}/reference", response_model=Variable)
    async def upload_reference_image(job_id: str, var_id: str, file: UploadFile = File(...)) -> Variable:
        job = _require_job(job_id)
        target = next((v for v in job.variables if v.id == var_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Variable {var_id} not found")
        suffix = Path(file.filename or "ref.png").suffix.lower() or ".png"
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
            raise HTTPException(status_code=400, detail="Unsupported image format. Use PNG, JPG, WebP, or BMP.")
        max_ref_bytes = 25 * 1024 * 1024
        refs_dir = store.job_dir(job_id) / "refs"
        refs_dir.mkdir(parents=True, exist_ok=True)
        raw_path = refs_dir / f"{var_id}_raw{suffix}"
        cutout_path = refs_dir / f"{var_id}_cutout.png"
        total = 0
        try:
            with raw_path.open("wb") as fh:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > max_ref_bytes:
                        raise HTTPException(status_code=413, detail="Reference image exceeds maximum size (25 MB).")
                    fh.write(chunk)
            if total == 0:
                raise HTTPException(status_code=400, detail="Uploaded reference image is empty")
            allow_ml = not bool(cfg_store.get().get("dry_run"))
            await asyncio.to_thread(ffmpeg_utils.remove_image_background, raw_path, cutout_path, allow_ml=allow_ml)
        except HTTPException:
            raw_path.unlink(missing_ok=True)
            cutout_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            raw_path.unlink(missing_ok=True)
            cutout_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Invalid or unreadable reference image.") from exc
        target.edit.reference_image_url = _rel_url(raw_path, cfg_settings.data_dir)
        target.edit.reference_cutout_url = _rel_url(cutout_path, cfg_settings.data_dir)
        if target.edit.action == "keep":
            target.edit.action = "replace_image"
        store.save(job)
        return target

    @app.post("/jobs/{job_id}/audio/transcribe")
    async def transcribe_job_audio(job_id: str) -> dict[str, list[TranscriptSegment]]:
        job = _require_job(job_id)
        audio_path = store.job_dir(job_id) / "audio.wav"
        allow_ml = not bool(cfg_store.get().get("dry_run"))
        segments, backend = await asyncio.to_thread(
            audio_pipeline.transcribe_audio,
            audio_path if audio_path.exists() else None,
            job.video.duration,
            allow_ml=allow_ml,
        )
        job.transcript = segments
        job.log.append(f"Transcribed {len(segments)} dialogue segments via {backend}.")
        store.save(job)
        return {"segments": segments}

    @app.post("/jobs/{job_id}/audio/layer")
    async def upload_audio_layer(job_id: str, file: UploadFile = File(...)) -> dict[str, str]:
        _require_job(job_id)
        suffix = Path(file.filename or "layer.mp3").suffix.lower() or ".mp3"
        if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}:
            raise HTTPException(status_code=400, detail="Unsupported audio format. Use MP3, WAV, M4A, AAC, OGG, or FLAC.")
        max_audio_bytes = 100 * 1024 * 1024
        audio_dir = store.job_dir(job_id) / "audio_work"
        audio_dir.mkdir(parents=True, exist_ok=True)
        dest = audio_dir / f"layer_{uuid.uuid4().hex[:6]}{suffix}"
        total = 0
        try:
            with dest.open("wb") as fh:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > max_audio_bytes:
                        raise HTTPException(status_code=413, detail="Audio file exceeds maximum size (100 MB).")
                    fh.write(chunk)
            if total == 0:
                raise HTTPException(status_code=400, detail="Uploaded audio file is empty")
            meta = await asyncio.to_thread(ffmpeg_utils.probe_audio, dest)
            if not meta.get("has_audio"):
                raise HTTPException(status_code=400, detail="Uploaded file does not contain a valid audio stream.")
        except HTTPException:
            dest.unlink(missing_ok=True)
            raise
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Invalid or unreadable audio file.") from exc
        return {"url": _rel_url(dest, cfg_settings.data_dir)}

    @app.post("/jobs/{job_id}/render", response_model=Job)
    async def render_job(job_id: str, body: RenderRequest) -> Job:
        existing = _require_job(job_id)
        running = active_job_tasks.get(("render", job_id))
        if running and not running.done():
            return existing
        job = store.update_progress(
            job_id,
            status="rendering",
            stage="Detecting Variables",
            progress=5,
            message="Queued video render...",
            error=None,
        )
        _spawn(
            pipeline.run_render_task(job_id, body, store, cfg_store, cfg_settings),
            key=("render", job_id),
        )
        return job

    @app.get("/jobs/{job_id}/status")
    async def job_status(job_id: str, poll: int = Query(default=0)):
        job = _require_job(job_id)
        if poll:
            return JSONResponse(content=json.loads(job.model_dump_json()))

        async def _stream() -> AsyncIterator[str]:
            with store.subscribe(job_id) as queue:
                current = store.get(job_id)
                if current is not None:
                    yield f"data: {current.model_dump_json()}\n\n"
                    if current.status in ("ready", "done", "error"):
                        return
                while True:
                    try:
                        nxt = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        latest = store.get(job_id)
                        if latest is not None:
                            yield ": keepalive\n\n"
                            if latest.status in ("ready", "done", "error"):
                                return
                        continue
                    yield f"data: {nxt.model_dump_json()}\n\n"
                    if nxt.status in ("ready", "done", "error"):
                        return

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/files/{rel_path:path}")
    async def serve_file(rel_path: str):
        base = cfg_settings.data_dir.resolve()
        candidate = (base / rel_path).resolve()
        if base not in candidate.parents and candidate != base:
            raise HTTPException(status_code=403, detail="Forbidden path")
        if not candidate.exists() or not candidate.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(candidate)

    return app


app = create_app()
