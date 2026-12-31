"""FFprobe / FFmpeg media utilities, frame extraction, background removal, and audio/video muxing."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

if TYPE_CHECKING:
    from app.models import RenderVideoSettings, Variable


def _run(cmd: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-1200:]}"
        )
    return proc


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str == "0/0":
        return 24.0
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            return round(num / den, 3) if den > 0 else 24.0
        except ValueError:
            return 24.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 24.0


def probe_video(video_path: Path) -> dict:
    proc = _run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ],
        timeout=30,
    )
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v_stream is None:
        raise ValueError(f"No video stream found in {video_path}")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    width = int(v_stream.get("width") or 1280)
    height = int(v_stream.get("height") or 720)
    fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate"))
    raw_dur = v_stream.get("duration") or info.get("format", {}).get("duration") or "0"
    try:
        duration = round(float(raw_dur), 3)
    except ValueError:
        duration = 0.0
    return {
        "width": width,
        "height": height,
        "fps": fps if fps > 0 else 24.0,
        "duration": duration,
        "has_audio": has_audio,
    }


def probe_audio(audio_path: Path) -> dict:
    proc = _run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(audio_path),
        ],
        timeout=30,
    )
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams", [])
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if a_stream is None:
        raise ValueError(f"No audio stream found in {audio_path}")
    raw_dur = a_stream.get("duration") or info.get("format", {}).get("duration") or "0"
    try:
        duration = round(float(raw_dur), 3)
    except ValueError:
        duration = 0.0
    return {
        "has_audio": True,
        "duration": duration,
        "codec": a_stream.get("codec_name"),
    }


def count_video_frames(video_path: Path) -> int:
    proc = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_read_frames,nb_frames",
            "-of",
            "json",
            str(video_path),
        ],
        timeout=30,
    )
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams", [])
    if not streams:
        return 0
    raw = streams[0].get("nb_read_frames") or streams[0].get("nb_frames") or 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def extract_keyframes(video_path: Path, out_dir: Path, fps: float = 1.0) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame_*.jpg"):
        old.unlink()

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            f"fps={fps},scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-q:v",
            "3",
            str(out_dir / "frame_%04d.jpg"),
        ]
    )
    frames = sorted(out_dir.glob("frame_*.jpg"))
    if not frames:
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-vframes",
                "1",
                "-q:v",
                "3",
                str(out_dir / "frame_0001.jpg"),
            ]
        )
        frames = sorted(out_dir.glob("frame_*.jpg"))

    results: list[dict] = []
    for idx, fpath in enumerate(frames):
        results.append(
            {
                "index": idx,
                "sec": round(idx / max(fps, 0.1), 2),
                "path": fpath,
            }
        )
    return results


def extract_audio(video_path: Path, out_wav: Path) -> bool:
    meta = probe_video(video_path)
    if not meta["has_audio"]:
        return False
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(out_wav),
        ]
    )
    return out_wav.exists()


def generate_sample_video(out_mp4: Path, duration: float = 4.0) -> Path:
    """Create a synthetic 720p demo clip with distinct moving subjects + audio."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        "color=c=#18202c:s=1280x720:r=24:d={d},"
        "drawbox=x=0:y=500:w=1280:h=220:color=#243040:t=fill,"
        "drawbox=x='240+140*sin(t*1.4)':y=200:w=220:h=360:color=#1f7a5c:t=fill,"
        "drawbox=x='285+140*sin(t*1.4)':y=130:w=130:h=95:color=#e0a97b:t=fill,"
        "drawbox=x='830-80*cos(t*1.1)':y='380+25*sin(t*2)':w=160:h=160:color=#e06d3b:t=fill"
    ).format(d=duration)
    af = f"aevalsrc=0.14*sin(2*PI*220*t)+0.09*sin(2*PI*330*t):s=44100:d={duration}"
    _run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            vf,
            "-f",
            "lavfi",
            "-i",
            af,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
    )
    return out_mp4


def crop_thumbnail(frame_path: Path, box_2d: list[int], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(frame_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        ymin, xmin, ymax, xmax = box_2d
        pad_y = int((ymax - ymin) * 0.08)
        pad_x = int((xmax - xmin) * 0.08)
        left = max(0, int(((xmin - pad_x) / 1000.0) * w))
        top = max(0, int(((ymin - pad_y) / 1000.0) * h))
        right = min(w, int(((xmax + pad_x) / 1000.0) * w))
        bottom = min(h, int(((ymax + pad_y) / 1000.0) * h))
        if right <= left + 4:
            right = min(w, left + 32)
        if bottom <= top + 4:
            bottom = min(h, top + 32)
        crop = rgb.crop((left, top, right, bottom))
        crop.thumbnail((320, 320))
        crop.save(out_path, format="JPEG", quality=88)
    return out_path


_REMBG_SESSION = None


def remove_image_background(src_path: Path, out_png: Path, *, allow_ml: bool = True) -> Path:
    """Create an RGBA cutout PNG using a cached rembg u2netp session if installed, else border-chroma matting."""
    global _REMBG_SESSION
    out_png.parent.mkdir(parents=True, exist_ok=True)
    if allow_ml:
        try:
            import rembg  # type: ignore

            if _REMBG_SESSION is None:
                _REMBG_SESSION = rembg.new_session("u2netp")
            data = src_path.read_bytes()
            cut = rembg.remove(data, session=_REMBG_SESSION)
            out_png.write_bytes(cut)
            return out_png
        except Exception:
            pass

    with Image.open(src_path) as im:
        rgba = im.convert("RGBA")
        arr = np.array(rgba, dtype=np.float32)
        h, w, _ = arr.shape
        border = np.concatenate(
            [
                arr[0, :, :3],
                arr[-1, :, :3],
                arr[:, 0, :3],
                arr[:, -1, :3],
            ],
            axis=0,
        )
        bg = np.median(border, axis=0)
        dist = np.linalg.norm(arr[:, :, :3] - bg, axis=2)
        # Soft ramp between distance 18 and 52
        alpha = np.clip((dist - 18.0) / 34.0, 0.0, 1.0)
        # Keep existing alpha if input already had meaningful transparency
        existing_alpha = arr[:, :, 3] / 255.0
        if float(np.min(existing_alpha)) < 0.95:
            final_alpha = existing_alpha
        else:
            # Ensure center stays visible even on near-solid graphics
            yy, xx = np.mgrid[0:h, 0:w]
            center_dist = np.sqrt(((xx - w / 2) / max(w / 2, 1)) ** 2 + ((yy - h / 2) / max(h / 2, 1)) ** 2)
            center_prior = np.clip(1.0 - (center_dist - 0.35) * 1.4, 0.0, 1.0) * 0.45
            final_alpha = np.clip(np.maximum(alpha, center_prior), 0.0, 1.0)
        arr[:, :, 3] = (final_alpha * 255.0).astype(np.float32)
        Image.fromarray(arr.astype(np.uint8), mode="RGBA").save(out_png, format="PNG")
    return out_png


def encode_frames_to_mp4(
    frames_dir: Path,
    pattern: str,
    fps: float,
    out_mp4: Path,
    grayscale: bool = False,
) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    if grayscale:
        vf = f"format=gray,{vf}"
    _run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            f"{fps:.3f}",
            "-i",
            str(frames_dir / pattern),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
    )
    return out_mp4


def resolution_height(resolution: str) -> int:
    return {"480p": 480, "720p": 720, "1080p": 1080}.get(resolution, 720)


def apply_fallback_visual_pass(
    input_video: Path,
    mask_video: Path | None,
    var: "Variable",
    video_cfg: "RenderVideoSettings",
    out_video: Path,
    data_dir: Path,
) -> Path:
    """FFmpeg masked visual pass used in dry-run / mock mode or local fallback."""
    out_video.parent.mkdir(parents=True, exist_ok=True)
    target_h = resolution_height(video_cfg.resolution)
    action = var.edit.action
    prompt = (var.edit.prompt or var.label).strip()
    digest = int(hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:6], 16)
    hue_angle = ((digest % 300) + 30) - 150  # deterministic shift away from 0
    blur_sigma = max(1, int(round(var.edit.feather / 3.0)))
    mask_strength = max(0.0, min(1.0, float(var.edit.mask_strength)))
    color_match = max(0.0, min(1.0, float(var.edit.color_match)))
    sat_boost = round(1.45 - 0.30 * color_match, 3)

    root = data_dir.resolve()
    ref_file: Path | None = None
    for candidate_url in (var.edit.reference_cutout_url, var.edit.reference_image_url):
        if candidate_url and candidate_url.startswith("/files/"):
            p = (root / candidate_url.removeprefix("/files/")).resolve()
            if p.is_relative_to(root) and p.exists():
                ref_file = p
                break

    meta = probe_video(input_video)
    src_w = max(2, int(meta.get("width") or 1280))
    src_h = max(2, int(meta.get("height") or 720))
    target_w = max(2, int(round((src_w / src_h) * target_h / 2)) * 2)
    src_fps = max(1.0, float(meta.get("fps") or 24.0))

    if action == "keep":
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(input_video),
                "-an",
                "-vf",
                f"scale={target_w}:{target_h},setsar=1,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                str(out_video),
            ]
        )
        return out_video

    if mask_video is None or not mask_video.exists():
        # Simple global pass
        vf = f"scale={target_w}:{target_h},hue=h={hue_angle * 0.25:.1f}"
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(input_video),
                "-an",
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                str(out_video),
            ]
        )
        return out_video

    ymin, xmin, ymax, xmax = var.box_2d
    box_w_ratio = max(0.12, (xmax - xmin) / 1000.0)
    box_h_ratio = max(0.12, (ymax - ymin) / 1000.0)
    cx_ratio = ((xmin + xmax) / 2000.0)
    cy_ratio = ((ymin + ymax) / 2000.0)

    if action == "remove":
        edit_chain = "boxblur=24:3"
    elif action == "replace_image" and ref_file is not None:
        edit_chain = f"hue=h={hue_angle * 0.2:.1f}:s=1.1"
    elif action == "swap_texture":
        edit_chain = f"hue=h={hue_angle}:s={sat_boost:.3f},eq=contrast=1.15"
    else:
        edit_chain = f"hue=h={hue_angle}:s={max(1.0, sat_boost - 0.12):.3f},eq=contrast=1.08:brightness=0.03"

    # Replicate the 0..255 gray mask into Y, U, and V planes directly so maskedmerge never auto-inserts
    # gray(pc)->yuv420p(tv) scaling (which leaves U=V=128 and leaks 50% chroma outside the mask).
    chroma_w = max(2, target_w // 2)
    chroma_h = max(2, target_h // 2)
    mask_filter = (
        f"[1:v]fps={src_fps:.3f},scale={target_w}:{target_h},setsar=1,format=gray,"
        f"gblur=sigma={blur_sigma},lut=y='val*{mask_strength:.3f}',split=3[my][mu][mv];"
        f"[mu]scale={chroma_w}:{chroma_h}[mu2];"
        f"[mv]scale={chroma_w}:{chroma_h}[mv2];"
        f"[my][mu2][mv2]mergeplanes=0x001020:yuv420p[m];"
    )

    # Build filter_complex using maskedmerge with feathered mask scaled to exact video size & fps
    if action == "replace_image" and ref_file is not None:
        filter_complex = (
            f"[0:v]scale={target_w}:{target_h},setsar=1,split=2[base][orig];"
            f"{mask_filter}"
            f"[2:v][base]scale2ref=w=iw*{box_w_ratio:.3f}:h=ih*{box_h_ratio:.3f}[ref_scaled][base2];"
            f"[base2][ref_scaled]overlay=x=W*{cx_ratio:.3f}-w/2:y=H*{cy_ratio:.3f}-h/2[edited];"
            f"[orig][edited][m]maskedmerge,format=yuv420p[outv]"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-i",
            str(mask_video),
            "-i",
            str(ref_file),
            "-filter_complex",
            filter_complex,
            "-map",
            "[outv]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            str(out_video),
        ]
    else:
        filter_complex = (
            f"[0:v]scale={target_w}:{target_h},setsar=1,split=2[orig][for_edit];"
            f"[for_edit]{edit_chain}[edited];"
            f"{mask_filter}"
            f"[orig][edited][m]maskedmerge,format=yuv420p[outv]"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-i",
            str(mask_video),
            "-filter_complex",
            filter_complex,
            "-map",
            "[outv]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            str(out_video),
        ]

    _run(cmd)
    return out_video


def apply_scene_restyle(
    input_video: Path,
    video_cfg: "RenderVideoSettings",
    out_video: Path,
) -> Path:
    out_video.parent.mkdir(parents=True, exist_ok=True)
    target_h = resolution_height(video_cfg.resolution)
    prompt = video_cfg.scene_prompt.strip().lower()
    if not prompt:
        vf = f"scale=-2:{target_h},format=yuv420p"
    elif any(w in prompt for w in ("sunset", "warm", "golden", "amber")):
        vf = f"scale=-2:{target_h},colorbalance=rs=0.14:gs=0.04:bs=-0.12,eq=contrast=1.08,format=yuv420p"
    elif any(w in prompt for w in ("cyber", "neon", "night", "noir", "blue")):
        vf = f"scale=-2:{target_h},colorbalance=rs=-0.12:gs=0.02:bs=0.16,eq=contrast=1.12,format=yuv420p"
    else:
        vf = f"scale=-2:{target_h},eq=contrast=1.06:saturation=1.12,format=yuv420p"

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            str(out_video),
        ]
    )
    return out_video


def _atempo_chain(factor: float) -> list[str]:
    """Chain FFmpeg atempo filters cleanly for any positive speed factor."""
    parts: list[str] = []
    f = factor
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        parts.append("atempo=0.5")
        f /= 0.5
    parts.append(f"atempo={f:.4f}")
    return parts


def mix_audio_tracks(
    dialogue_wav: Path | None,
    background_wav: Path | None,
    music_path: Path | None,
    out_wav: Path,
    duration: float,
    dialogue_vol: float = 1.0,
    bg_vol: float = 0.8,
    music_vol: float = 0.5,
    pitch_semitones: float = 0.0,
    reverb: str = "none",
) -> Path:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    inputs: list[Path] = []
    filter_parts: list[str] = []
    labels: list[str] = []

    if dialogue_wav and dialogue_wav.exists():
        idx = len(inputs)
        inputs.append(dialogue_wav)
        chain: list[str] = ["aresample=44100", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
        if abs(pitch_semitones) > 0.05:
            ratio = 2.0 ** (pitch_semitones / 12.0)
            chain.append(f"asetrate={int(round(44100 * ratio))}")
            chain.append("aresample=44100")
            chain.extend(_atempo_chain(1.0 / ratio))
        reverb_map = {
            "room": "aecho=0.8:0.88:28:0.25",
            "hall": "aecho=0.8:0.88:55|90:0.35|0.22",
            "cathedral": "aecho=0.8:0.9:90|160|240:0.45|0.32|0.2",
        }
        if reverb in reverb_map:
            chain.append(reverb_map[reverb])
        chain.append(f"volume={dialogue_vol:.3f}")
        chain.append(f"apad=whole_dur={max(duration, 0.5):.3f}")
        chain.append(f"atrim=0:{max(duration, 0.5):.3f}")
        filter_parts.append(f"[{idx}:a]{','.join(chain)}[dlg]")
        labels.append("[dlg]")

    if background_wav and background_wav.exists():
        idx = len(inputs)
        inputs.append(background_wav)
        filter_parts.append(
            f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={bg_vol:.3f},apad=whole_dur={max(duration, 0.5):.3f},atrim=0:{max(duration, 0.5):.3f}[bg]"
        )
        labels.append("[bg]")

    if music_path and music_path.exists():
        idx = len(inputs)
        inputs.append(music_path)
        filter_parts.append(
            f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={music_vol:.3f},apad=whole_dur={max(duration, 0.5):.3f},atrim=0:{max(duration, 0.5):.3f}[mus]"
        )
        labels.append("[mus]")

    if not labels:
        _run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r=44100:cl=stereo:d={max(duration, 0.5):.3f}",
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ]
        )
        return out_wav

    cmd = ["ffmpeg", "-y"]
    for p in inputs:
        cmd.extend(["-i", str(p)])

    if len(labels) == 1:
        filter_complex = filter_parts[0].rsplit("[", 1)[0] + "[outa]"
    else:
        joined = "".join(labels)
        filter_complex = ";".join(filter_parts) + f";{joined}amix=inputs={len(labels)}:duration=first:normalize=0[outa]"

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[outa]",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(out_wav),
        ]
    )
    _run(cmd)
    return out_wav


def mux_video_audio(video_path: Path, audio_path: Path | None, out_mp4: Path) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if audio_path and audio_path.exists():
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-i",
                str(audio_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ]
        )
    else:
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ]
        )
    return out_mp4
