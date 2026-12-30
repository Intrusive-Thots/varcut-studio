# VarCut Studio — AI Video Variable Editor

**VarCut Studio** is a local-first **Hybrid** AI Video Variable Editor. Upload a video clip, automatically discover and mask every character, prop, wardrobe item, and background into editable `{{var_n}}` variables, swap or remove them via **Free Local** (ComfyUI + Wan 2.2 VACE / Animate + SAM 2.1 + Qwen2.5-VL) or **Optimal Cloud** (fal.ai Kling O1 + Gemini 2.5 Flash + ElevenLabs / Runway Aleph 2.0), refine audio in the integrated Audio Studio, and review results in a synchronized Before / After split-screen viewer.

---

## Architecture

```text
varcut-studio/
├── apps/web/                 # Next.js 14 App Router + Tailwind Studio UI (:3000)
├── services/worker/          # Python FastAPI async worker (:8000)
│   └── app/adapters/         # vision_discover, sam2_tracker, comfyui_client,
│                             # cloud_video_client, audio_pipeline, ffmpeg_utils
├── workflows/                # ComfyUI API templates (Wan 2.2 VACE & Wan 2.2 Animate)
├── scripts/                  # setup.{sh,ps1}, start.{sh,ps1}, run_task.mjs, configure_keys.py,
│                             # download_models.py, bootstrap_cloud_comfy.sh
└── docs/API.md               # Worker REST + SSE contract
```

---

## Quick Start

### 1. Run Automated Installer

**macOS / Linux:**
```bash
./scripts/setup.sh
# Or include local ML libraries + ComfyUI + VRAM-matched model weights:
./scripts/setup.sh --local-ml --comfyui --download-models
```

**Windows (PowerShell):**
```powershell
.\scripts\setup.ps1
# Or include local ML + ComfyUI + models:
.\scripts\setup.ps1 -LocalML -InstallComfyUI -DownloadModels
```

Or via npm scripts (cross-platform): `npm run setup`, `npm run setup:local`, and `npm run setup:models`.
For remote CUDA cloud GPU pods running headless ComfyUI over an SSH tunnel, use `bash scripts/bootstrap_cloud_comfy.sh`.

### 2. Configure Provider Mode & API Keys
Walk through the interactive wizard (with exact URLs and live validation checks) to generate `.env` and `apps/web/.env.local`:
```bash
npm run setup:keys
```
- **Optimal Cloud:** `FAL_KEY`, `GEMINI_API_KEY`, optional `ELEVENLABS_API_KEY` and `RUNWAY_API_SECRET`.
- **Free Local:** Optionally set `HF_TOKEN` for gated Hugging Face downloads; leave paid keys blank.
- **Hybrid:** Supports both and lets you switch cleanly from the UI Header Provider Toggle (`Hybrid` | `Free Local` | `Optimal Cloud`) + `Dry-Run` switch.

### 3. Launch VarCut Studio
```bash
npm run dev
```
Open **http://localhost:3000** (worker API runs on `http://localhost:8000`).

---

## Verification & Tests

```bash
# Python worker unit & FastAPI integration tests
npm test

# Frontend TypeScript check & production build
npm run typecheck
npm run build
```
