"""SAM 2.1 video mask tracking + fast NumPy color-spatial tracker fallback."""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from app.adapters.ffmpeg_utils import encode_frames_to_mp4
from app.config import module_available, settings

logger = logging.getLogger(__name__)

_SAM2_FALLBACKS = (
    ("sam2.1_hiera_large.pt", "configs/sam2.1/sam2.1_hiera_l.yaml"),
    ("sam2.1_hiera_base_plus.pt", "configs/sam2.1/sam2.1_hiera_b+.yaml"),
    ("sam2.1_hiera_small.pt", "configs/sam2.1/sam2.1_hiera_s.yaml"),
    ("sam2.1_hiera_tiny.pt", "configs/sam2.1/sam2.1_hiera_t.yaml"),
)


def _resolve_sam2_checkpoint() -> tuple[Path, str]:
    candidates = [(settings.sam2_checkpoint, settings.sam2_config), *_SAM2_FALLBACKS]
    for ckpt_name, cfg_name in candidates:
        for base in (settings.models_dir / "sam2", settings.models_dir):
            cand = base / ckpt_name
            if cand.exists():
                return cand, cfg_name
    raise FileNotFoundError(
        f"SAM 2.1 checkpoint missing: {settings.models_dir / 'sam2' / settings.sam2_checkpoint}"
    )


def _hex_to_rgb(color_hex: str) -> tuple[int, int, int]:
    h = color_hex.lstrip("#")
    if len(h) != 6:
        return (245, 158, 11)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _extract_frames_for_tracking(video_path: Path, frames_dir: Path, target_fps: float) -> list[Path]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    for p in frames_dir.glob("src_*.jpg"):
        p.unlink()
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            f"fps={target_fps:.3f},scale=320:-2",
            "-q:v",
            "4",
            str(frames_dir / "src_%04d.jpg"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed extracting tracking frames: {proc.stderr[-600:]}")
    return sorted(frames_dir.glob("src_*.jpg"))


def _save_mask_and_overlay(
    src_frames: list[Path],
    masks: list[np.ndarray],
    color_hex: str,
    fps: float,
    out_dir: Path,
    var_id: str,
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    work_m = Path(tempfile.mkdtemp(prefix=f"_tmp_m_{var_id}_", dir=out_dir))
    work_o = Path(tempfile.mkdtemp(prefix=f"_tmp_o_{var_id}_", dir=out_dir))
    rgb_color = np.array(_hex_to_rgb(color_hex), dtype=np.float32)

    try:
        for i, (fpath, mask) in enumerate(zip(src_frames, masks), start=1):
            with Image.open(fpath) as im:
                frame = np.array(im.convert("RGB"), dtype=np.float32)
            mh, mw = frame.shape[:2]
            if mask.shape != (mh, mw):
                mask_img = Image.fromarray((mask * 255).astype(np.uint8)).resize((mw, mh), Image.BILINEAR)
                m = np.array(mask_img, dtype=np.float32) / 255.0
            else:
                m = mask.astype(np.float32)

            gray_u8 = np.clip(m * 255.0, 0, 255).astype(np.uint8)
            Image.fromarray(gray_u8, mode="L").save(work_m / f"f_{i:04d}.png")

            # Colored semi-transparent overlay + crisp edge outline
            alpha = (m > 0.35).astype(np.float32)
            padded = np.pad(alpha, 1, mode="constant")
            eroded = (
                padded[1:-1, 1:-1]
                * padded[:-2, 1:-1]
                * padded[2:, 1:-1]
                * padded[1:-1, :-2]
                * padded[1:-1, 2:]
            )
            edge = np.clip(alpha - eroded, 0.0, 1.0)
            blended = frame * (1.0 - 0.45 * alpha[:, :, None]) + rgb_color * (0.45 * alpha[:, :, None])
            blended = blended * (1.0 - 0.85 * edge[:, :, None]) + rgb_color * (0.85 * edge[:, :, None])
            Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8), mode="RGB").save(
                work_o / f"f_{i:04d}.jpg", quality=88
            )

        mask_mp4 = out_dir / f"mask_{var_id}.mp4"
        overlay_mp4 = out_dir / f"overlay_{var_id}.mp4"
        encode_frames_to_mp4(work_m, "f_%04d.png", fps, mask_mp4, grayscale=True)
        encode_frames_to_mp4(work_o, "f_%04d.jpg", fps, overlay_mp4, grayscale=False)
        return mask_mp4, overlay_mp4
    finally:
        shutil.rmtree(work_m, ignore_errors=True)
        shutil.rmtree(work_o, ignore_errors=True)


def _track_with_sam2(
    video_path: Path,
    src_frames: list[Path],
    fps: float,
    var_id: str,
    color_hex: str,
    out_dir: Path,
    box_2d: list[int] | None,
    point_xy: tuple[float, float] | None,
    point_sec: float,
) -> tuple[Path, Path, list[int]]:
    import torch
    from sam2.build_sam import build_sam2_video_predictor  # type: ignore

    ckpt, sam2_cfg = _resolve_sam2_checkpoint()
    device = "cuda" if torch.cuda.is_available() else ("xpu" if hasattr(torch, "xpu") and torch.xpu.is_available() else "cpu")
    predictor = build_sam2_video_predictor(sam2_cfg, str(ckpt), device=device)
    state = None

    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = Path(tempfile.mkdtemp(prefix=f"_sam_frames_{var_id}_", dir=out_dir))
    try:
        for i, fp in enumerate(src_frames):
            shutil.copy2(fp, frames_dir / f"{i:05d}.jpg")
        with Image.open(src_frames[0]) as im:
            w, h = im.size

        state = predictor.init_state(video_path=str(frames_dir))
        seed_idx = max(0, min(len(src_frames) - 1, int(round(point_sec * fps))))

        if point_xy is not None:
            pts = np.array([[point_xy[0] * w, point_xy[1] * h]], dtype=np.float32)
            lbls = np.array([1], dtype=np.int32)
            _, _, out_logits = predictor.add_new_points_or_box(
                inference_state=state,
                frame_idx=seed_idx,
                obj_id=1,
                points=pts,
                labels=lbls,
            )
        else:
            ymin, xmin, ymax, xmax = box_2d or [150, 150, 850, 850]
            box_px = np.array(
                [xmin / 1000.0 * w, ymin / 1000.0 * h, xmax / 1000.0 * w, ymax / 1000.0 * h],
                dtype=np.float32,
            )
            _, _, out_logits = predictor.add_new_points_or_box(
                inference_state=state,
                frame_idx=seed_idx,
                obj_id=1,
                box=box_px,
            )

        masks_by_idx: dict[int, np.ndarray] = {}
        for f_idx, _, logits in predictor.propagate_in_video(state):
            masks_by_idx[f_idx] = (logits[0, 0].cpu().numpy() > 0.0).astype(np.float32)

        ordered = [masks_by_idx.get(i, np.zeros((h, w), dtype=np.float32)) for i in range(len(src_frames))]
        seed_mask = ordered[seed_idx]
        ys, xs = np.where(seed_mask > 0.5)
        if len(ys) > 0:
            resolved_box = [
                int(ys.min() / h * 1000),
                int(xs.min() / w * 1000),
                int((ys.max() + 1) / h * 1000),
                int((xs.max() + 1) / w * 1000),
            ]
        else:
            resolved_box = box_2d or [200, 200, 800, 800]

        mask_mp4, overlay_mp4 = _save_mask_and_overlay(src_frames, ordered, color_hex, fps, out_dir, var_id)
        return mask_mp4, overlay_mp4, resolved_box
    finally:
        shutil.rmtree(frames_dir, ignore_errors=True)
        del state
        del predictor
        if device == "xpu" and hasattr(torch, "xpu"):
            torch.xpu.empty_cache()
        elif device == "cuda":
            torch.cuda.empty_cache()


def _track_with_numpy_fallback(
    src_frames: list[Path],
    fps: float,
    var_id: str,
    color_hex: str,
    out_dir: Path,
    box_2d: list[int] | None,
    point_xy: tuple[float, float] | None,
    point_sec: float,
) -> tuple[Path, Path, list[int]]:
    arrays = []
    for fp in src_frames:
        with Image.open(fp) as im:
            arrays.append(np.array(im.convert("RGB"), dtype=np.float32))

    h, w, _ = arrays[0].shape
    seed_idx = max(0, min(len(arrays) - 1, int(round(point_sec * fps))))
    seed_frame = arrays[seed_idx]
    yy, xx = np.mgrid[0:h, 0:w]

    if point_xy is not None:
        px = int(np.clip(point_xy[0] * w, 0, w - 1))
        py = int(np.clip(point_xy[1] * h, 0, h - 1))
        r = max(6, int(min(h, w) * 0.04))
        patch = seed_frame[max(0, py - r) : min(h, py + r + 1), max(0, px - r) : min(w, px + r + 1)]
        target_rgb = np.median(patch.reshape(-1, 3), axis=0)
        color_dist = np.linalg.norm(seed_frame - target_rgb, axis=2)
        spatial_dist = np.sqrt(((xx - px) / (w * 0.25)) ** 2 + ((yy - py) / (h * 0.25)) ** 2)
        seed_mask = (color_dist < 44.0) & (spatial_dist < 1.25)
        if np.sum(seed_mask) < 25:
            seed_mask = spatial_dist < 0.45
        ys, xs = np.where(seed_mask)
        resolved_box = [
            int(max(0, ys.min() / h * 1000)),
            int(max(0, xs.min() / w * 1000)),
            int(min(1000, (ys.max() + 1) / h * 1000)),
            int(min(1000, (xs.max() + 1) / w * 1000)),
        ]
    else:
        resolved_box = list(box_2d or [150, 150, 850, 850])
        ymin, xmin, ymax, xmax = resolved_box
        y0, y1 = max(0, int(ymin / 1000.0 * h)), min(h, int(ymax / 1000.0 * h))
        x0, x1 = max(0, int(xmin / 1000.0 * w)), min(w, int(xmax / 1000.0 * w))
        if y1 <= y0 + 2:
            y1 = min(h, y0 + 16)
        if x1 <= x0 + 2:
            x1 = min(w, x0 + 16)
        patch = seed_frame[y0:y1, x0:x1]
        target_rgb = np.median(patch.reshape(-1, 3), axis=0)
        px = (x0 + x1) // 2
        py = (y0 + y1) // 2
        # Check if full background
        is_bg = (xmax - xmin) > 850 and (ymax - ymin) > 850
        if is_bg:
            border = np.concatenate([seed_frame[0], seed_frame[-1], seed_frame[:, 0], seed_frame[:, -1]], axis=0)
            target_rgb = np.median(border, axis=0)

    is_full_bg = (resolved_box[3] - resolved_box[1]) > 850 and (resolved_box[2] - resolved_box[0]) > 850
    box_rx = max(12.0, ((resolved_box[3] - resolved_box[1]) / 1000.0) * w * 0.65)
    box_ry = max(12.0, ((resolved_box[2] - resolved_box[0]) / 1000.0) * h * 0.65)

    cx, cy = float(px), float(py)
    masks: list[np.ndarray] = []

    for frame in arrays:
        cdist = np.linalg.norm(frame - target_rgb, axis=2)
        if is_full_bg:
            m = (cdist < 48.0).astype(np.float32)
            if float(m.mean()) < 0.15:
                m = np.ones((h, w), dtype=np.float32) * 0.8
        else:
            sdist = np.sqrt(((xx - cx) / box_rx) ** 2 + ((yy - cy) / box_ry) ** 2)
            m_bool = (cdist < 48.0) & (sdist < 1.35)
            if int(np.sum(m_bool)) < 18:
                m_bool = sdist < 0.72
            ys, xs = np.where(m_bool)
            if len(ys) > 0:
                cx = 0.7 * float(xs.mean()) + 0.3 * cx
                cy = 0.7 * float(ys.mean()) + 0.3 * cy
            m = m_bool.astype(np.float32)
        masks.append(m)

    mask_mp4, overlay_mp4 = _save_mask_and_overlay(src_frames, masks, color_hex, fps, out_dir, var_id)
    return mask_mp4, overlay_mp4, resolved_box


def track_variable(
    video_path: Path,
    video_meta: dict,
    var_id: str,
    color_hex: str,
    out_dir: Path,
    box_2d: list[int] | None = None,
    point_xy: tuple[float, float] | None = None,
    point_sec: float = 0.0,
    allow_sam2: bool = True,
) -> tuple[Path, Path, list[int], str]:
    """Generate grayscale mask_<var>.mp4 + colored overlay_<var>.mp4.

    Returns (mask_mp4, overlay_mp4, resolved_box_2d, backend_used).
    """
    track_fps = min(float(video_meta.get("fps") or 24.0), 12.0)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = Path(tempfile.mkdtemp(prefix=f"_track_src_{var_id}_", dir=out_dir))
    try:
        src_frames = _extract_frames_for_tracking(video_path, frames_dir, track_fps)
        if not src_frames:
            raise RuntimeError("No frames extracted for mask tracking")

        if allow_sam2 and module_available("sam2") and module_available("torch"):
            try:
                m_mp4, o_mp4, rbox = _track_with_sam2(
                    video_path, src_frames, track_fps, var_id, color_hex, out_dir, box_2d, point_xy, point_sec
                )
                return m_mp4, o_mp4, rbox, "sam2.1"
            except Exception as exc:
                logger.warning("SAM 2.1 tracking failed for %s (%s); falling back to color-spatial tracker.", var_id, exc)

        m_mp4, o_mp4, rbox = _track_with_numpy_fallback(
            src_frames, track_fps, var_id, color_hex, out_dir, box_2d, point_xy, point_sec
        )
        return m_mp4, o_mp4, rbox, "color-spatial"
    finally:
        shutil.rmtree(frames_dir, ignore_errors=True)
