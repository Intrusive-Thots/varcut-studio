#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKER_DIR="$ROOT_DIR/services/worker"
WEB_DIR="$ROOT_DIR/apps/web"

if [[ -f "$ROOT_DIR/.env" ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# || "$line" != *=* ]] && continue
    key="${line%%=*}"
    val="${line#*=}"
    key="$(echo "$key" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    val="$(echo "$val" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    if [[ "$val" =~ ^\".*\"$ || "$val" =~ ^\'.*\'$ ]]; then
      val="${val:1:${#val}-2}"
    else
      val="${val%%[[:space:]]#*}"
      val="$(echo "$val" | sed 's/[[:space:]]*$//')"
    fi
    if [[ -z "${!key+x}" ]]; then
      export "$key=$val"
    fi
  done < "$ROOT_DIR/.env"
fi

VARCUT_MODE="${VARCUT_MODE:-hybrid}"
COMFYUI_URL="${COMFYUI_URL:-http://127.0.0.1:8188}"
VENV_UVICORN="$WORKER_DIR/.venv/bin/uvicorn"

if [[ ! -x "$VENV_UVICORN" ]]; then
  echo "[ERROR] Worker venv not found at $VENV_UVICORN" >&2
  echo "Run ./scripts/setup.sh (or npm run setup) first." >&2
  exit 1
fi

PIDS=()
cleanup() {
  echo ""
  echo "Shutting down VarCut Studio services..."
  for pid in "${PIDS[@]:-}"; do
    if kill -0 "$pid" >/dev/null 2>&1; then
      kill "$pid" >/dev/null 2>&1 || true
    fi
  done
}
trap cleanup SIGINT SIGTERM EXIT

if [[ "$VARCUT_MODE" == "hybrid" || "$VARCUT_MODE" == "free_local" ]]; then
  if curl -fsS --max-time 1 "$COMFYUI_URL/system_stats" >/dev/null 2>&1; then
    echo "[OK] ComfyUI online at $COMFYUI_URL"
  elif [[ "${1:-}" != "--no-comfyui" && ! "$COMFYUI_URL" =~ ^http://(127\.0\.0\.1|localhost):8188/?$ ]]; then
    echo "[INFO] COMFYUI_URL=$COMFYUI_URL points to a remote/tunneled server; skipping local ComfyUI startup."
  elif [[ "${1:-}" != "--no-comfyui" && -f "$ROOT_DIR/runtime/ComfyUI/main.py" ]]; then
    COMFY_ARGS=(--listen 127.0.0.1 --port 8188 --disable-auto-launch --disable-mmap)
    if ! command -v nvidia-smi >/dev/null 2>&1 || ! nvidia-smi -L >/dev/null 2>&1; then
      COMFY_ARGS+=(--cpu)
      echo "Starting headless ComfyUI on CPU at $COMFYUI_URL..."
    else
      echo "Starting headless ComfyUI (GPU) at $COMFYUI_URL..."
    fi
    "$WORKER_DIR/.venv/bin/python" "$ROOT_DIR/runtime/ComfyUI/main.py" "${COMFY_ARGS[@]}" &
    PIDS+=("$!")
  else
    echo "[INFO] ComfyUI not reachable at $COMFYUI_URL (Hybrid mode will use Cloud keys or FFmpeg Dry-Run preview)."
  fi
fi

echo "Starting FastAPI worker on http://localhost:8000 ..."
"$VENV_UVICORN" app.main:app --app-dir "$WORKER_DIR" --host 0.0.0.0 --port 8000 --reload &
PIDS+=("$!")

echo "Starting Next.js Studio on http://localhost:3000 ..."
npm --prefix "$WEB_DIR" run dev &
PIDS+=("$!")

wait
