#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WEB_DIR="$ROOT_DIR/apps/web"
WORKER_DIR="$ROOT_DIR/services/worker"
RUNTIME_DIR="$ROOT_DIR/runtime"
COMFY_DIR="$RUNTIME_DIR/ComfyUI"

INSTALL_COMFYUI=false
DOWNLOAD_MODELS=false
LOCAL_ML=false
SKIP_TORCH=false

for arg in "$@"; do
  case "$arg" in
    --comfyui) INSTALL_COMFYUI=true ;;
    --download-models) DOWNLOAD_MODELS=true; LOCAL_ML=true ;;
    --local-ml) LOCAL_ML=true ;;
    --skip-torch) SKIP_TORCH=true ;;
    -h|--help)
      cat <<'EOF'
VarCut Studio — Automated Setup (macOS / Linux)

Usage: ./scripts/setup.sh [options]
  --local-ml          Install local ML packages (Transformers, SAM 2, Whisper, Demucs, Kokoro)
  --comfyui           Clone & install ComfyUI + WanVideoWrapper + KJNodes + VideoHelperSuite
  --download-models   Run VRAM-aware model downloader (implies --local-ml)
  --skip-torch        Skip PyTorch installation (useful for lightweight cloud-only dev)
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

OS_NAME="$(uname -s)"
echo "================================================================="
echo " VarCut Studio Setup ($OS_NAME)"
echo "================================================================="

missing=0

check_bin() {
  local name="$1"
  local hint="$2"
  if ! command -v "$name" >/dev/null 2>&1; then
    echo "[MISSING] $name not found. Install with: $hint" >&2
    missing=1
  fi
}

if [[ "$OS_NAME" == "Darwin" ]]; then
  check_bin node "brew install node@22"
  check_bin python3 "brew install python@3.12"
  check_bin ffmpeg "brew install ffmpeg"
  check_bin ffprobe "brew install ffmpeg"
  check_bin git "xcode-select --install || brew install git"
else
  check_bin node "curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt-get install -y nodejs"
  check_bin python3 "sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip"
  check_bin ffmpeg "sudo apt-get update && sudo apt-get install -y ffmpeg"
  check_bin ffprobe "sudo apt-get update && sudo apt-get install -y ffmpeg"
  check_bin git "sudo apt-get update && sudo apt-get install -y git"
fi

if [[ "$missing" -ne 0 ]]; then
  echo "Please install the missing system dependencies above and re-run setup." >&2
  exit 1
fi

NODE_VER="$(node -v | sed 's/^v//' | cut -d. -f1)"
if [[ "$NODE_VER" -lt 20 ]]; then
  echo "[ERROR] Node.js >= 20 required (found $(node -v))." >&2
  exit 1
fi

PY_OK="$(python3 -c 'import sys; print(int(sys.version_info >= (3, 10)))')"
if [[ "$PY_OK" -ne 1 ]]; then
  echo "[ERROR] Python >= 3.10 required (found $(python3 --version))." >&2
  exit 1
fi

echo "[OK] Node $(node -v), $(python3 --version), ffmpeg $(ffmpeg -version | head -n1 | awk '{print $3}')"

HAS_NVIDIA=false
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  HAS_NVIDIA=true
  GPU_INFO="$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -n1)"
  echo "[OK] NVIDIA GPU detected: $GPU_INFO"
else
  echo "[INFO] No NVIDIA GPU detected via nvidia-smi (CPU / Cloud mode)."
fi

echo ""
echo "--- 1/4: Environment files ---"
if [[ ! -f "$ROOT_DIR/.env" ]]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  echo "Created .env from .env.example"
fi
if [[ ! -f "$WEB_DIR/.env.local" && -f "$WEB_DIR/.env.local.example" ]]; then
  cp "$WEB_DIR/.env.local.example" "$WEB_DIR/.env.local"
  echo "Created apps/web/.env.local"
fi

echo ""
echo "--- 2/4: Installing Frontend dependencies (apps/web) ---"
npm --prefix "$WEB_DIR" install

echo ""
echo "--- 3/4: Setting up Python Worker (.venv) ---"
if [[ ! -d "$WORKER_DIR/.venv" ]]; then
  python3 -m venv "$WORKER_DIR/.venv"
fi
VENV_PY="$WORKER_DIR/.venv/bin/python"
VENV_PIP="$WORKER_DIR/.venv/bin/pip"

"$VENV_PIP" install --upgrade pip wheel setuptools

TORCH_EXTRA_ARGS=()
if [[ "$SKIP_TORCH" == "false" ]]; then
  if [[ "$HAS_NVIDIA" == "true" ]]; then
    echo "Installing PyTorch (CUDA 12.4 wheel)..."
    TORCH_EXTRA_ARGS=(--extra-index-url https://download.pytorch.org/whl/cu124)
    "$VENV_PIP" install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
  elif [[ "$OS_NAME" == "Darwin" ]]; then
    echo "Installing PyTorch (Apple Silicon / macOS)..."
    "$VENV_PIP" install torch torchvision torchaudio
  else
    echo "Installing PyTorch (CPU wheel)..."
    "$VENV_PIP" install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu
  fi
fi

"$VENV_PIP" install -r "$WORKER_DIR/requirements.txt"

if [[ "$LOCAL_ML" == "true" ]]; then
  echo "Installing optional local ML stack (Transformers, SAM 2.1, Whisper, Demucs, Kokoro)..."
  if [[ "$HAS_NVIDIA" != "true" ]]; then
    export SAM2_BUILD_CUDA=0
  fi
  "$VENV_PIP" install "${TORCH_EXTRA_ARGS[@]}" -r "$WORKER_DIR/requirements-local.txt"
fi

echo ""
echo "--- 4/4: ComfyUI & Models ---"
if [[ "$INSTALL_COMFYUI" == "true" ]]; then
  mkdir -p "$RUNTIME_DIR"
  if [[ ! -d "$COMFY_DIR" ]]; then
    echo "Cloning ComfyUI into $COMFY_DIR..."
    git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
  else
    echo "ComfyUI already exists at $COMFY_DIR"
  fi
  "$VENV_PIP" install "${TORCH_EXTRA_ARGS[@]}" -r "$COMFY_DIR/requirements.txt"

  CUSTOM_DIR="$COMFY_DIR/custom_nodes"
  mkdir -p "$CUSTOM_DIR"

  clone_node() {
    local repo_url="$1"
    local dir_name="$2"
    if [[ ! -d "$CUSTOM_DIR/$dir_name" ]]; then
      echo "Cloning custom node $dir_name..."
      git clone --depth 1 "$repo_url" "$CUSTOM_DIR/$dir_name"
      if [[ -f "$CUSTOM_DIR/$dir_name/requirements.txt" ]]; then
        "$VENV_PIP" install "${TORCH_EXTRA_ARGS[@]}" -r "$CUSTOM_DIR/$dir_name/requirements.txt" || true
      fi
    else
      echo "Custom node $dir_name already installed."
    fi
  }

  clone_node "https://github.com/kijai/ComfyUI-WanVideoWrapper.git" "ComfyUI-WanVideoWrapper"
  clone_node "https://github.com/kijai/ComfyUI-WanAnimatePreprocess.git" "ComfyUI-WanAnimatePreprocess"
  clone_node "https://github.com/kijai/ComfyUI-KJNodes.git" "ComfyUI-KJNodes"
  clone_node "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git" "ComfyUI-VideoHelperSuite"
  "$VENV_PIP" install onnx gguf || true
else
  echo "Skipping ComfyUI install (pass --comfyui for Free Local rendering)."
fi

if [[ "$DOWNLOAD_MODELS" == "true" ]]; then
  "$VENV_PY" "$ROOT_DIR/scripts/download_models.py"
fi

echo ""
echo "================================================================="
echo " Setup Complete!"
echo " Next steps:"
echo "   1. Configure API keys / provider mode: npm run setup:keys"
echo "   2. Start VarCut Studio:                npm run dev"
echo "================================================================="
