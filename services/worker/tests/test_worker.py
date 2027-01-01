"""Comprehensive unit & FastAPI integration tests for VarCut Studio worker."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

WORKER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = WORKER_ROOT.parents[1]
if str(WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKER_ROOT))

from app.adapters import audio_pipeline, cloud_video_client, comfyui_client, ffmpeg_utils, vision_discover
from app.config import Settings
from app.main import create_app
from app.models import RenderVideoSettings, Variable, VariableEdit


def _poll_until_settled(client: TestClient, job_id: str, timeout_sec: float = 40.0) -> dict:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        resp = client.get(f"/jobs/{job_id}/status?poll=1")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("ready", "done", "error"):
            return data
        time.sleep(0.2)
    raise AssertionError(f"Job {job_id} did not settle within {timeout_sec}s")


def test_ffmpeg_utils_pipeline(tmp_path: Path) -> None:
    clip = tmp_path / "sample.mp4"
    ffmpeg_utils.generate_sample_video(clip, duration=2.0)
    assert clip.exists()

    meta = ffmpeg_utils.probe_video(clip)
    assert meta["width"] == 1280
    assert meta["height"] == 720
    assert meta["has_audio"] is True
    assert meta["duration"] >= 1.8

    kfs = ffmpeg_utils.extract_keyframes(clip, tmp_path / "kfs", fps=1.0)
    assert len(kfs) >= 2
    assert Path(kfs[0]["path"]).exists()

    wav = tmp_path / "audio.wav"
    assert ffmpeg_utils.extract_audio(clip, wav) is True
    assert wav.exists() and wav.stat().st_size > 1000

    # Background removal produces RGBA PNG
    raw_img = tmp_path / "prop.png"
    im = Image.new("RGB", (120, 120), (255, 255, 255))
    for y in range(30, 90):
        for x in range(30, 90):
            im.putpixel((x, y), (220, 70, 40))
    im.save(raw_img)
    cutout = ffmpeg_utils.remove_image_background(raw_img, tmp_path / "cutout.png")
    with Image.open(cutout) as out_im:
        assert out_im.mode == "RGBA"
        # Corner should become transparent
        assert out_im.getpixel((0, 0))[3] < 40

    mixed = tmp_path / "mixed.wav"
    ffmpeg_utils.mix_audio_tracks(
        wav,
        wav,
        None,
        mixed,
        duration=2.0,
        dialogue_vol=1.1,
        bg_vol=0.6,
        pitch_semitones=2.0,
        reverb="hall",
    )
    assert mixed.exists() and mixed.stat().st_size > 1000

    muxed = tmp_path / "muxed.mp4"
    ffmpeg_utils.mux_video_audio(clip, mixed, muxed)
    mux_meta = ffmpeg_utils.probe_video(muxed)
    assert mux_meta["width"] == 1280
    assert mux_meta["has_audio"] is True


def test_comfyui_workflow_templates() -> None:
    char_var = Variable(
        id="var_1",
        label="Man in Green Cloak",
        category="character",
        color="#f59e0b",
        edit=VariableEdit(action="replace_prompt", prompt="armored cybernetic samurai"),
    )
    obj_var = Variable(
        id="var_2",
        label="Crate",
        category="object",
        color="#10b981",
        edit=VariableEdit(action="remove"),
    )
    assert comfyui_client.select_template(char_var) == "wan22_animate_swap.json"
    assert comfyui_client.select_template(obj_var) == "wan22_vace_swap.json"

    video_cfg = RenderVideoSettings(resolution="720p", quality="balanced", motion_strength=0.85, seed=12345)
    for var in (char_var, obj_var):
        tpl = comfyui_client.select_template(var)
        params = comfyui_client.build_workflow_params(
            source_name="source.mp4",
            mask_name=f"mask_{var.id}.mp4",
            reference_name="ref.png",
            variable=var,
            video_cfg=video_cfg,
            fps=24.0,
            width=1280,
            height=720,
            num_frames=48,
            output_prefix=f"out_{var.id}",
        )
        payload = comfyui_client.build_workflow_payload(tpl, params, workflows_dir=REPO_ROOT / "workflows")
        dumped = json.dumps(payload)
        assert "{{" not in dumped
        assert isinstance(payload["1"]["inputs"]["custom_width"], int)
        assert payload["1"]["inputs"]["custom_width"] == 1280
        assert "force_size" not in payload["1"]["inputs"]
        assert payload["1"]["inputs"]["frame_load_cap"] % 4 == 1
        if tpl == "wan22_vace_swap.json":
            assert payload["6"]["inputs"]["base_precision"] == "bf16"
            assert payload["6"]["inputs"]["quantization"] == "disabled"
            assert payload["11"]["inputs"]["image_embeds"] == ["10", 0]
        else:
            assert payload["6"]["class_type"] == "OnnxDetectionModelLoader"
            assert payload["16"]["class_type"] == "PoseAndFaceDetection"
            assert payload["17"]["class_type"] == "DrawViTPose"
            assert payload["18"]["class_type"] == "CLIPVisionLoader"
            assert payload["11"]["inputs"]["force_offload"] is True
            assert payload["11"]["inputs"]["colormatch"] == "mkl"
            assert "mode" not in payload["11"]["inputs"]


def test_cloud_prompt_builder(tmp_path: Path) -> None:
    ref = tmp_path / "samurai.png"
    Image.new("RGB", (64, 64), (200, 100, 30)).save(ref)

    v1 = Variable(
        id="var_1",
        label="Traveler",
        category="character",
        color="#f59e0b",
        edit=VariableEdit(
            action="replace_image",
            prompt="armored samurai",
            reference_cutout_url="/files/samurai.png",
        ),
    )
    v2 = Variable(
        id="var_2",
        label="Backdrop",
        category="background",
        color="#10b981",
        edit=VariableEdit(action="replace_prompt", prompt="rainy neon street"),
    )
    plan = cloud_video_client.build_cloud_edit_prompt(
        [v1, v2], scene_prompt="wet reflections", motion_strength=0.9, data_dir=tmp_path
    )
    assert "@Video1" in plan["prompt"]
    assert "@Element1" in plan["prompt"]
    assert len(plan["elements_paths"]) == 1
    assert "rainy neon street" in plan["prompt"]
    assert "wet reflections" in plan["prompt"]


def test_discovery_prompt_not_empty() -> None:
    prompt = vision_discover.build_discovery_prompt()
    assert "box_2d" in prompt
    assert "character" in prompt


def test_fastapi_full_dry_run_lifecycle(tmp_path: Path) -> None:
    clip = tmp_path / "input.mp4"
    ffmpeg_utils.generate_sample_video(clip, duration=2.0)

    settings = Settings(
        data_dir=tmp_path / "data",
        workflows_dir=REPO_ROOT / "workflows",
        dry_run=True,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Health & Provider Toggle
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["ffmpeg"] is True

        put_cfg = client.put("/config", json={"mode": "free_local"})
        assert put_cfg.status_code == 200
        assert put_cfg.json()["mode"] == "free_local"

        put_hybrid = client.put("/config", json={"mode": "hybrid", "dry_run": True})
        assert put_hybrid.status_code == 200
        assert put_hybrid.json()["mode"] == "hybrid"

        # 2. Upload Video
        with clip.open("rb") as fh:
            up = client.post("/jobs/upload", files={"file": ("demo.mp4", fh, "video/mp4")})
        assert up.status_code == 200
        job = up.json()
        job_id = job["id"]
        assert job["video"]["width"] == 1280
        assert len(job["keyframes"]) >= 2
        assert job["audio_url"] is not None

        # 3. Auto Variable Discovery + Tracking
        disc = client.post(f"/jobs/{job_id}/discover", json={})
        assert disc.status_code == 200
        ready_job = _poll_until_settled(client, job_id)
        assert ready_job["status"] == "ready"
        assert len(ready_job["variables"]) >= 2

        first_var = ready_job["variables"][0]
        assert first_var["mask_url"]
        assert first_var["overlay_url"]
        mask_resp = client.get(first_var["mask_url"])
        assert mask_resp.status_code == 200

        # 4. Point-Prompted Add Variable
        pt_resp = client.post(
            f"/jobs/{job_id}/add-point-variable",
            json={"sec": 0.5, "x": 0.65, "y": 0.55, "label": "Orange Crate", "category": "object"},
        )
        assert pt_resp.status_code == 200
        pt_var = pt_resp.json()
        assert pt_var["source"] == "point"
        assert pt_var["mask_url"]

        # 5. Patch Variable & Upload Reference Cutout
        patch_resp = client.patch(
            f"/jobs/{job_id}/variables/{first_var['id']}",
            json={
                "edit": {
                    "action": "replace_prompt",
                    "prompt": "armored cybernetic samurai",
                    "feather": 12.0,
                }
            },
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["edit"]["action"] == "replace_prompt"

        ref_png = tmp_path / "ref.png"
        Image.new("RGB", (96, 96), (255, 255, 255)).save(ref_png)
        with ref_png.open("rb") as rfh:
            ref_resp = client.post(
                f"/jobs/{job_id}/variables/{pt_var['id']}/reference",
                files={"file": ("ref.png", rfh, "image/png")},
            )
        assert ref_resp.status_code == 200
        assert ref_resp.json()["edit"]["reference_cutout_url"] is not None

        # 6. Transcribe Audio
        tr_resp = client.post(f"/jobs/{job_id}/audio/transcribe")
        assert tr_resp.status_code == 200
        assert len(tr_resp.json()["segments"]) >= 1

        # 7. Render with modified variable + Audio Studio FX
        render_resp = client.post(
            f"/jobs/{job_id}/render",
            json={
                "video": {
                    "resolution": "480p",
                    "quality": "draft",
                    "motion_strength": 0.85,
                    "scene_prompt": "golden hour atmosphere",
                    "seed": 424242,
                    "seed_locked": True,
                },
                "audio": {
                    "mode": "modify",
                    "separate_stems": True,
                    "edited_script": "Cybernetic traveler crosses the studio.",
                    "segments": [],
                    "voice": "af_heart",
                    "music_layer_url": None,
                    "dialogue_volume": 1.0,
                    "background_volume": 0.6,
                    "music_volume": 0.4,
                    "pitch_semitones": 2.0,
                    "reverb": "hall",
                },
            },
        )
        assert render_resp.status_code == 200
        done_job = _poll_until_settled(client, job_id, timeout_sec=60.0)
        assert done_job["status"] == "done", done_job.get("error")
        assert done_job["output_url"] is not None

        # Verify output MP4 is downloadable and valid
        out_resp = client.get(done_job["output_url"])
        assert out_resp.status_code == 200
        rendered_file = tmp_path / "downloaded_final.mp4"
        rendered_file.write_bytes(out_resp.content)
        out_meta = ffmpeg_utils.probe_video(rendered_file)
        assert out_meta["height"] == 480
        assert out_meta["has_audio"] is True


def test_installer_scripts_cli_smoke(tmp_path: Path) -> None:
    env_out = tmp_path / ".env"
    web_env_out = tmp_path / ".env.local"
    proc1 = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "configure_keys.py"),
            "--non-interactive",
            "--mode",
            "hybrid",
            "--env-path",
            str(env_out),
            "--web-env-path",
            str(web_env_out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "VARCUT_MODE=hybrid" in env_out.read_text()
    assert "NEXT_PUBLIC_WORKER_URL=" in web_env_out.read_text()
    assert "mode=hybrid" in proc1.stdout

    proc2 = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "download_models.py"),
            "--dry-run",
            "--vram-gb",
            "12",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "12GB" in proc2.stdout
    assert "sam2.1_hiera_small.pt" in proc2.stdout
    assert "Wan2.2-VACE-Fun-A14B" in proc2.stdout
    assert "Wan2.2-Animate-14B-Q5_K_M.gguf" in proc2.stdout


def test_fal_and_runway_aleph2_http_contracts(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import httpx

    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 256)
    ref = tmp_path / "ref.png"
    Image.new("RGB", (32, 32), (10, 120, 220)).save(ref)

    seen_requests: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode()) if request.headers.get("content-type", "").startswith("application/json") and request.content else None
        seen_requests.append((request.method, url, body))
        if url == "https://rest.fal.ai/storage/upload/initiate?storage_type=gcs":
            return httpx.Response(200, json={"upload_url": "https://storage.googleapis.com/fal-test/put", "file_url": f"https://v3.fal.media/files/{body['file_name']}"})
        if url == "https://storage.googleapis.com/fal-test/put":
            return httpx.Response(200)
        if url == "https://queue.fal.run/status/1":
            return httpx.Response(200, json={"status": "COMPLETED"})
        if url == "https://queue.fal.run/resp/1":
            return httpx.Response(200, json={"video": {"url": "https://v3.fal.media/out.mp4"}})
        if url.startswith("https://queue.fal.run/"):
            return httpx.Response(200, json={"status_url": "https://queue.fal.run/status/1", "response_url": "https://queue.fal.run/resp/1"})
        if url == "https://v3.fal.media/out.mp4":
            return httpx.Response(200, content=b"fal-mp4-bytes")
        if url == "https://api.dev.runwayml.com/v1/uploads":
            return httpx.Response(200, json={"runwayUri": "runway://ephemeral/123", "uploadUrl": "https://s3.runway.test/up", "fields": {"key": "k"}})
        if url == "https://s3.runway.test/up":
            return httpx.Response(204)
        if url == "https://api.dev.runwayml.com/v1/video_to_video":
            return httpx.Response(200, json={"id": "rw-task-1"})
        if url == "https://api.dev.runwayml.com/v1/tasks/rw-task-1":
            return httpx.Response(200, json={"status": "SUCCEEDED", "output": ["https://cdn.runway.test/out.mp4"]})
        if url == "https://cdn.runway.test/out.mp4":
            return httpx.Response(200, content=b"runway-mp4-bytes")
        raise AssertionError(f"Unexpected URL: {request.method} {url}")

    transport = httpx.MockTransport(handler)
    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_async_client(
            transport=transport,
            trust_env=False,
            **{k: v for k, v in kw.items() if k not in ("transport", "trust_env")},
        ),
    )
    async def _fast_sleep(_: float) -> None:
        return None
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    monkeypatch.setenv("FAL_KEY", "test-fal-key")
    monkeypatch.setenv("RUNWAY_API_SECRET", "test-rw-secret")
    monkeypatch.setattr(cloud_video_client, "RUNWAY_DATA_URI_MAX_BYTES", 100)  # force /v1/uploads for video
    monkeypatch.setattr(cloud_video_client.settings, "runway_model", "aleph2")
    monkeypatch.setattr(cloud_video_client.settings, "fal_model", "fal-ai/kling-video/o1/video-to-video/edit")

    var = Variable(
        id="var_1",
        label="Hero",
        category="character",
        color="#f59e0b",
        first_seen_sec=1.25,
        edit=VariableEdit(action="replace_image", prompt="knight", reference_cutout_url="/files/ref.png"),
    )

    fal_out = asyncio.run(
        cloud_video_client.run_fal_edit(
            vid, [var], RenderVideoSettings(), keep_audio=True, out_video=tmp_path / "fal_out.mp4", data_dir=tmp_path
        )
    )
    assert fal_out.read_bytes() == b"fal-mp4-bytes"
    assert any(u == "https://rest.fal.ai/storage/upload/initiate?storage_type=gcs" for _, u, _ in seen_requests)

    rw_out = asyncio.run(
        cloud_video_client.run_runway_aleph_edit(
            vid, [var], RenderVideoSettings(), out_video=tmp_path / "rw_out.mp4", data_dir=tmp_path
        )
    )
    assert rw_out.read_bytes() == b"runway-mp4-bytes"
    v2v_calls = [b for m, u, b in seen_requests if m == "POST" and u.endswith("/v1/video_to_video")]
    assert len(v2v_calls) == 1
    assert v2v_calls[0]["model"] == "aleph2"
    assert v2v_calls[0]["videoUri"] == "runway://ephemeral/123"
    assert v2v_calls[0]["keyframes"][0]["seconds"] == 1.25


def test_fallback_render_non16_9_and_mismatched_mask_fps(tmp_path: Path) -> None:
    """Reproduces 848x540 (30fps) source + 320x204 (12fps) mask maskedmerge size mismatch."""
    src_mp4 = tmp_path / "source_848x540.mp4"
    mask_mp4 = tmp_path / "mask_320x204.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=#223344:s=848x540:r=30:d=2.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src_mp4),
        ],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=white:s=320x204:r=12:d=1.9",
            "-vf", "format=gray", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mask_mp4),
        ],
        check=True, capture_output=True, text=True,
    )
    var = Variable(
        id="var_2",
        label="Cloak",
        category="wardrobe",
        color="#10b981",
        edit=VariableEdit(action="replace_prompt", prompt="crimson silk cloak", feather=8.0),
    )
    out_mp4 = tmp_path / "out_480p.mp4"
    ffmpeg_utils.apply_fallback_visual_pass(
        src_mp4, mask_mp4, var, RenderVideoSettings(resolution="480p"), out_mp4, tmp_path
    )
    assert out_mp4.exists() and out_mp4.stat().st_size > 1000
    meta = ffmpeg_utils.probe_video(out_mp4)
    assert meta["height"] == 480


def test_comfyui_mask_normalization_matches_frame_count(tmp_path: Path) -> None:
    """Normalized ComfyUI mask must have exact target width, height, fps, and num_frames."""
    mask_in = tmp_path / "mask_12fps.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=white:s=320x204:r=12:d=1.9",
            "-vf", "format=gray", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mask_in),
        ],
        check=True, capture_output=True, text=True,
    )
    mask_norm = tmp_path / "mask_norm.mp4"
    comfyui_client.normalize_mask_for_comfyui(mask_in, mask_norm, width=752, height=480, fps=30.0, num_frames=61)
    assert mask_norm.exists()
    meta = ffmpeg_utils.probe_video(mask_norm)
    assert meta["width"] == 752
    assert meta["height"] == 480
    assert ffmpeg_utils.count_video_frames(mask_norm) == 61


def test_comfyui_onnx_device_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """WAN_ONNX_DEVICE lets local Arc XPU workers request CUDAExecutionProvider on remote pods."""
    var = Variable(
        id="var_1",
        label="Host",
        category="character",
        color="#38bdf8",
        edit=VariableEdit(action="replace_prompt", prompt="stylized robot"),
    )
    monkeypatch.setenv("WAN_ONNX_DEVICE", "CUDAExecutionProvider")
    params = comfyui_client.build_workflow_params(
        source_name="src.mp4",
        mask_name="mask.mp4",
        reference_name="ref.png",
        variable=var,
        video_cfg=RenderVideoSettings(resolution="480p", quality="draft", seed=1),
        fps=16.0,
        width=480,
        height=480,
        num_frames=17,
        output_prefix="test",
    )
    assert params["ONNX_DEVICE"] == "CUDAExecutionProvider"


def test_comfyui_animate_no_loop_and_env_int(monkeypatch: pytest.MonkeyPatch) -> None:
    """FRAME_WINDOW_SIZE matches NUM_FRAMES so 81-frame chunks do not trigger ping-pong looping."""
    monkeypatch.setenv("WAN_BLOCKS_TO_SWAP", "12  # 24GB override")
    monkeypatch.setenv("WAN_VACE_BLOCKS_TO_SWAP", "")
    var = Variable(
        id="var_1",
        label="Host",
        category="character",
        color="#38bdf8",
        edit=VariableEdit(action="replace_image", prompt="cyberpunk host"),
    )
    assert comfyui_client.select_template(var, has_ref=True) == "wan22_animate_swap.json"
    prompt_var = Variable(
        id="var_2",
        label="Host",
        category="character",
        color="#38bdf8",
        edit=VariableEdit(action="replace_prompt", prompt="stylized robot"),
    )
    assert comfyui_client.select_template(prompt_var, has_ref=False) == "wan22_vace_swap.json"

    params = comfyui_client.build_workflow_params(
        source_name="src.mp4",
        mask_name="mask.mp4",
        reference_name="ref.png",
        variable=var,
        video_cfg=RenderVideoSettings(resolution="480p", quality="draft", seed=7),
        fps=16.0,
        width=480,
        height=480,
        num_frames=81,
        output_prefix="noloop",
    )
    assert params["BLOCKS_TO_SWAP"] == 12
    assert params["VACE_BLOCKS_TO_SWAP"] == 2
    assert params["FRAME_WINDOW_SIZE"] == params["NUM_FRAMES"] == 81
    wf = comfyui_client.build_workflow_payload("wan22_animate_swap.json", params)
    assert wf["11"]["inputs"]["frame_window_size"] == 81


def test_comfyui_detection_model_family_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """YOLO lookup must never fall back to ViTPose ONNX weights."""
    det = tmp_path / "models" / "detection"
    det.mkdir(parents=True)
    (det / "vitpose-l-wholebody.onnx").write_bytes(b"fake")
    monkeypatch.setattr(comfyui_client.settings, "comfyui_dir", tmp_path)
    monkeypatch.delenv("WAN_YOLO_MODEL", raising=False)
    monkeypatch.delenv("WAN_VITPOSE_MODEL", raising=False)
    assert comfyui_client._pick_comfy_model("detection", ("yolov10m.onnx",), "WAN_YOLO_MODEL", "yolov10m.onnx") == "yolov10m.onnx"
    assert comfyui_client._pick_comfy_model("detection", ("vitpose-l-wholebody.onnx",), "WAN_VITPOSE_MODEL", "vitpose-l-wholebody.onnx") == "vitpose-l-wholebody.onnx"


def test_comfyui_mask_seek_past_end_clamps_to_last_frame(tmp_path: Path) -> None:
    """Seeking past a slightly shorter mask must still emit num_frames instead of 0 frames."""
    mask_in = tmp_path / "short_mask.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=white:s=320x180:r=12:d=1.0",
            "-vf", "format=gray", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mask_in),
        ],
        check=True, capture_output=True, text=True,
    )
    mask_out = tmp_path / "tail_mask.mp4"
    comfyui_client.normalize_mask_for_comfyui(
        mask_in, mask_out, width=320, height=176, fps=16.0, num_frames=17, start_sec=2.5
    )
    assert ffmpeg_utils.count_video_frames(mask_out) == 17


def test_upload_enforces_max_upload_mb(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app

    cfg = Settings(data_dir=tmp_path / "data", max_upload_mb=1)
    client = TestClient(create_app(cfg))
    oversized = b"0" * (1024 * 1024 + 64)
    resp = client.post("/jobs/upload", files={"file": ("big.mp4", oversized, "video/mp4")})
    assert resp.status_code == 413


def test_fallback_maskedmerge_no_chroma_leak_and_keep(tmp_path: Path) -> None:
    """mask_strength=0.0 and action=keep must preserve source RGB without chroma leak."""
    import numpy as np
    from PIL import Image

    def _mean_rgb(video_path: Path) -> np.ndarray:
        png = tmp_path / f"{video_path.stem}.png"
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(video_path), "-frames:v", "1", str(png)],
            check=True, capture_output=True, text=True,
        )
        return np.array(Image.open(png).convert("RGB"), dtype=np.float32).mean(axis=(0, 1))

    src = tmp_path / "solid.mp4"
    mask = tmp_path / "white_mask.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=#1f7a5c:s=320x180:r=24:d=0.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src),
        ],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=white:s=320x180:r=24:d=0.5",
            "-vf", "format=gray", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mask),
        ],
        check=True, capture_output=True, text=True,
    )
    src_rgb = _mean_rgb(src)

    var_zero = Variable(
        id="v1", label="Obj", category="object", color="#38bdf8",
        edit=VariableEdit(action="replace_prompt", prompt="crimson cube", mask_strength=0.0, feather=0.0),
    )
    out_zero = tmp_path / "out_zero.mp4"
    ffmpeg_utils.apply_fallback_visual_pass(src, mask, var_zero, RenderVideoSettings(resolution="480p"), out_zero, tmp_path)
    assert np.abs(_mean_rgb(out_zero) - src_rgb).mean() < 3.0

    var_full = var_zero.model_copy(deep=True)
    var_full.edit.mask_strength = 1.0
    out_full = tmp_path / "out_full.mp4"
    ffmpeg_utils.apply_fallback_visual_pass(src, mask, var_full, RenderVideoSettings(resolution="480p"), out_full, tmp_path)
    assert np.abs(_mean_rgb(out_full) - src_rgb).mean() > 10.0

    var_keep = Variable(
        id="v2", label="Obj", category="object", color="#38bdf8",
        edit=VariableEdit(action="keep", prompt="ignored"),
    )
    out_keep = tmp_path / "out_keep.mp4"
    ffmpeg_utils.apply_fallback_visual_pass(src, mask, var_keep, RenderVideoSettings(resolution="480p"), out_keep, tmp_path)
    assert np.abs(_mean_rgb(out_keep) - src_rgb).mean() < 3.0


def test_upload_reference_audio_and_corrupt_cleanup(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app

    data_dir = tmp_path / "data"
    cfg = Settings(data_dir=data_dir, dry_run=True)
    client = TestClient(create_app(cfg))

    # Corrupt video upload -> 400, no leaked job dir, no temp path in detail
    bad_vid = client.post("/jobs/upload", files={"file": ("bad.mp4", b"not a video", "video/mp4")})
    assert bad_vid.status_code == 400
    assert str(tmp_path) not in bad_vid.json()["detail"]
    jobs_dir = data_dir / "jobs"
    assert not jobs_dir.exists() or list(jobs_dir.iterdir()) == []

    # Sample job + invalid reference image + invalid audio layer
    sample = client.post("/jobs/sample").json()
    jid = sample["id"]
    pt = client.post(f"/jobs/{jid}/add-point-variable", json={"sec": 0.5, "x": 0.5, "y": 0.5}).json()
    vid = pt["id"]

    bad_ref = client.post(
        f"/jobs/{jid}/variables/{vid}/reference",
        files={"file": ("fake.png", b"not an image", "image/png")},
    )
    assert bad_ref.status_code == 400
    assert not (data_dir / "jobs" / jid / "refs" / f"{vid}_raw.png").exists()

    bad_audio = client.post(
        f"/jobs/{jid}/audio/layer",
        files={"file": ("fake.mp3", b"plain text", "audio/mpeg")},
    )
    assert bad_audio.status_code == 400
    audio_dir = data_dir / "jobs" / jid / "audio_work"
    assert not audio_dir.exists() or list(audio_dir.iterdir()) == []

    # Valid audio-only WAV must pass validation (probe_audio, not probe_video)
    wav_file = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", str(wav_file)],
        check=True, capture_output=True, text=True,
    )
    good_audio = client.post(
        f"/jobs/{jid}/audio/layer",
        files={"file": ("tone.wav", wav_file.read_bytes(), "audio/wav")},
    )
    assert good_audio.status_code == 200
    assert good_audio.json()["url"].endswith(".wav")

    # pipeline._data_path must reject path traversal outside data_dir
    from app import pipeline
    assert pipeline._data_path("/files/../../.env", data_dir) is None


def test_vision_discover_truncated_json_recovery() -> None:
    truncated = '[{"label": "Host", "category": "character", "keyframe_index": 0, "box_2d": [100, 100, 800, 500]}, {"label": "Cut'
    items = vision_discover._extract_json_array(truncated)
    assert len(items) == 1
    assert items[0]["label"] == "Host"


def test_audio_clone_and_elevenlabs_sts_contracts(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import math
    import wave
    import httpx
    import numpy as np

    sr = 22050
    dur = 0.6
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    sig = 0.5 * np.sin(2 * math.pi * 130.0 * t)
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype("<i2")

    ref_wav = tmp_path / "ref_130hz.wav"
    with wave.open(str(ref_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    est_f0 = audio_pipeline._estimate_speaker_f0_hz(ref_wav)
    assert est_f0 is not None
    assert 115.0 <= est_f0 <= 145.0

    # Build real MP3 bytes for the mocked ElevenLabs STS response so ffmpeg conversion succeeds
    mock_mp3 = tmp_path / "mock_sts.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(ref_wav), "-c:a", "libmp3lame", "-q:a", "5", str(mock_mp3)],
        check=True,
        capture_output=True,
    )
    mp3_bytes = mock_mp3.read_bytes()

    sts_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sts_urls.append(f"{request.method} {request.url}")
        assert request.headers.get("xi-api-key") == "test-el-key"
        return httpx.Response(200, content=mp3_bytes)

    transport = httpx.MockTransport(handler)
    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_async_client(
            transport=transport,
            trust_env=False,
            **{k: v for k, v in kw.items() if k not in ("transport", "trust_env")},
        ),
    )
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-el-key")

    sts_out = tmp_path / "sts_out.wav"
    out_path, backend = asyncio.run(
        audio_pipeline.synthesize_dialogue(
            "",
            "elevenlabs_sts_rachel",
            "elevenlabs",
            sts_out,
            dur,
            ref_audio_wav=ref_wav,
        )
    )
    assert sts_urls == ["POST https://api.elevenlabs.io/v1/speech-to-speech/21m00Tcm4TlvDq8ikWAM"]
    assert backend == "elevenlabs-sts (21m00Tcm4TlvDq8ikWAM)"
    assert out_path.exists() and out_path.stat().st_size > 1000
    with wave.open(str(out_path), "rb") as out_wf:
        assert out_wf.getframerate() == 44100
        assert out_wf.getnchannels() == 2


