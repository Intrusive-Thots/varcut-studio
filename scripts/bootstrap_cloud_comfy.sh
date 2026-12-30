#!/usr/bin/env bash
# Bootstrap headless ComfyUI + Wan 2.2 VACE/Animate (FP8) on a fresh Ubuntu/CUDA cloud GPU pod.
# Usage:
#   bash bootstrap_cloud_comfy.sh [--dir /workspace/ComfyUI] [--port 8188] [--no-start]
set -euo pipefail

COMFY_DIR="${COMFY_DIR:-/workspace/ComfyUI}"
PORT="8188"
START_SERVER=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) COMFY_DIR="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --no-start) START_SERVER=0; shift ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

echo "[1/5] Checking GPU & system prerequisites..."
if ! command -v nvidia-smi >/dev/null 2>&1; then
  echo "[WARN] nvidia-smi not found; continuing anyway."
else
  nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
fi
command -v git >/dev/null 2>&1 || { apt-get update && apt-get install -y git; }
command -v ffmpeg >/dev/null 2>&1 || { apt-get update && apt-get install -y ffmpeg; }

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -m pip install -U pip huggingface_hub hf_transfer >/dev/null

echo "[2/5] Installing/updating ComfyUI at $COMFY_DIR..."
mkdir -p "$(dirname "$COMFY_DIR")"
if [[ ! -d "$COMFY_DIR/.git" ]]; then
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
fi
"$PYTHON_BIN" -m pip install -r "$COMFY_DIR/requirements.txt"

echo "[3/5] Installing VarCut custom nodes..."
clone_node() {
  local url="$1" name="$2"
  local dest="$COMFY_DIR/custom_nodes/$name"
  if [[ ! -d "$dest/.git" ]]; then
    git clone --depth 1 "$url" "$dest"
  fi
  if [[ -f "$dest/requirements.txt" ]]; then
    "$PYTHON_BIN" -m pip install -r "$dest/requirements.txt"
  fi
}

clone_node "https://github.com/kijai/ComfyUI-WanVideoWrapper.git" "ComfyUI-WanVideoWrapper"
clone_node "https://github.com/kijai/ComfyUI-WanAnimatePreprocess.git" "ComfyUI-WanAnimatePreprocess"
clone_node "https://github.com/kijai/ComfyUI-KJNodes.git" "ComfyUI-KJNodes"
clone_node "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git" "ComfyUI-VideoHelperSuite"

echo "[4/5] Downloading Wan 2.2 FP8 & detection models into $COMFY_DIR/models..."
HF_HUB_ENABLE_HF_TRANSFER=1 "$PYTHON_BIN" - "$COMFY_DIR" <<'PY'
import os
import shutil
import sys
from pathlib import Path
from huggingface_hub import hf_hub_download

comfy_models = Path(sys.argv[1]) / "models"
token = os.getenv("HF_TOKEN") or None

# Exact repos/files matching scripts/download_models.py & workflows/*.json
SPECS = [
    ("Wan-AI/Wan2.2-Animate-14B", "process_checkpoint/det/yolov10m.onnx", "detection"),
    ("JunkyByte/easy_ViTPose", "onnx/wholebody/vitpose-l-wholebody.onnx", "detection"),
    ("Kijai/WanVideo_comfy", "Wan2_1_VAE_bf16.safetensors", "vae"),
    ("Kijai/WanVideo_comfy", "umt5-xxl-enc-fp8_e4m3fn.safetensors", "text_encoders"),
    ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/clip_vision/clip_vision_h.safetensors", "clip_vision"),
    ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_fun_vace_high_noise_14B_fp8_scaled.safetensors", "diffusion_models"),
    ("Kijai/WanVideo_comfy_fp8_scaled", "Wan22Animate/Wan2_2-Animate-14B_fp8_scaled_e4m3fn_KJ_v2.safetensors", "diffusion_models"),
]

for repo_id, filename, subdir in SPECS:
    dest_dir = comfy_models / subdir
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / Path(filename).name
    if target.exists() and target.stat().st_size > 0:
        print(f"  [SKIP] {target}")
        continue
    print(f"  [GET]  {repo_id} :: {filename} -> {target}")
    downloaded = Path(hf_hub_download(repo_id=repo_id, filename=filename, local_dir=str(dest_dir), token=token))
    if downloaded.resolve() != target.resolve() and not target.exists():
        try:
            target.symlink_to(downloaded.resolve())
        except OSError:
            shutil.copy2(downloaded, target)

print("All cloud ComfyUI models ready.")
PY

echo "[5/5] Bootstrap complete."
echo ""
echo "From your Windows PC, open an SSH tunnel:"
echo "  ssh -N -L 18188:127.0.0.1:${PORT} <user>@<pod-host> -p <ssh-port>"
echo ""
echo "Then set in your local .env (keep VARCUT_MODE=free_local):"
echo "  COMFYUI_URL=http://127.0.0.1:18188"
echo "  WAN_ONNX_DEVICE=CUDAExecutionProvider"
echo "  WAN_BLOCKS_TO_SWAP=0          # use 10 on 24GB GPUs"
echo "  WAN_VACE_BLOCKS_TO_SWAP=0"
echo ""

if [[ "$START_SERVER" -eq 1 ]]; then
  echo "Starting ComfyUI on 127.0.0.1:${PORT} (SSH-tunnel only)..."
  exec "$PYTHON_BIN" "$COMFY_DIR/main.py" --listen 127.0.0.1 --port "$PORT"
fi
