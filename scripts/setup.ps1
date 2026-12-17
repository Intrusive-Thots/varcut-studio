<#
.SYNOPSIS
  VarCut Studio — Automated Windows Setup (PowerShell)
.EXAMPLE
  .\scripts\setup.ps1
  .\scripts\setup.ps1 -LocalML -InstallComfyUI -DownloadModels
#>
param(
  [switch]$LocalML,
  [switch]$InstallComfyUI,
  [switch]$DownloadModels,
  [switch]$SkipTorch
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$WebDir = Join-Path $RootDir "apps\web"
$WorkerDir = Join-Path $RootDir "services\worker"
$RuntimeDir = Join-Path $RootDir "runtime"
$ComfyDir = Join-Path $RuntimeDir "ComfyUI"

if ($DownloadModels) { $LocalML = $true }

Write-Host "================================================================="
Write-Host " VarCut Studio Setup (Windows)"
Write-Host "================================================================="

$Missing = $false
function Require-Bin($Name, $Hint) {
  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
    Write-Host "[MISSING] $Name not found. Install with: $Hint" -ForegroundColor Red
    $script:Missing = $true
  }
}

Require-Bin "node" "winget install OpenJS.NodeJS.LTS"
Require-Bin "python" "winget install Python.Python.3.12"
Require-Bin "ffmpeg" "winget install Gyan.FFmpeg"
Require-Bin "ffprobe" "winget install Gyan.FFmpeg"
Require-Bin "git" "winget install Git.Git"

if ($Missing) {
  throw "Install missing system binaries above, open a new terminal, and re-run setup.ps1."
}

$NodeMajor = [int]((node -v).TrimStart('v').Split('.')[0])
if ($NodeMajor -lt 20) {
  throw "Node.js >= 20 required (found $(node -v))."
}

$HasNvidia = $false
if (Get-Command "nvidia-smi" -ErrorAction SilentlyContinue) {
  try {
    $GpuInfo = (nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | Select-Object -First 1)
    if ($LASTEXITCODE -eq 0 -and $GpuInfo) {
      $HasNvidia = $true
      Write-Host "[OK] NVIDIA GPU detected: $GpuInfo" -ForegroundColor Green
    }
  } catch {}
}
if (-not $HasNvidia) {
  Write-Host "[INFO] No NVIDIA GPU detected (CPU / Cloud mode)." -ForegroundColor Yellow
}

if (-not (Test-Path (Join-Path $RootDir ".env"))) {
  Copy-Item (Join-Path $RootDir ".env.example") (Join-Path $RootDir ".env")
  Write-Host "Created .env from .env.example"
}
if (-not (Test-Path (Join-Path $WebDir ".env.local")) -and (Test-Path (Join-Path $WebDir ".env.local.example"))) {
  Copy-Item (Join-Path $WebDir ".env.local.example") (Join-Path $WebDir ".env.local")
  Write-Host "Created apps\web\.env.local"
}

Write-Host "`n--- 1/3: Installing Frontend dependencies ---"
Push-Location $WebDir
npm install
Pop-Location

Write-Host "`n--- 2/3: Setting up Python Worker (.venv) ---"
$VenvDir = Join-Path $WorkerDir ".venv"
if (-not (Test-Path $VenvDir)) {
  python -m venv $VenvDir
}
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$VenvPip = Join-Path $VenvDir "Scripts\pip.exe"

& $VenvPy -m pip install --upgrade pip wheel setuptools
if (-not $SkipTorch) {
  if ($HasNvidia) {
    Write-Host "Installing PyTorch (CUDA 12.4 wheel)..."
    & $VenvPip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
  } else {
    Write-Host "Installing PyTorch (CPU wheel)..."
    & $VenvPip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu
  }
}
& $VenvPip install -r (Join-Path $WorkerDir "requirements.txt")

if ($LocalML) {
  Write-Host "Installing local ML stack..."
  & $VenvPip install -r (Join-Path $WorkerDir "requirements-local.txt")
}

Write-Host "`n--- 3/3: ComfyUI & Models ---"
if ($InstallComfyUI) {
  New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
  if (-not (Test-Path $ComfyDir)) {
    git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git $ComfyDir
  }
  & $VenvPip install -r (Join-Path $ComfyDir "requirements.txt")
  $CustomDir = Join-Path $ComfyDir "custom_nodes"
  New-Item -ItemType Directory -Force -Path $CustomDir | Out-Null

  $Nodes = @(
    @{ Url = "https://github.com/kijai/ComfyUI-WanVideoWrapper.git"; Name = "ComfyUI-WanVideoWrapper" },
    @{ Url = "https://github.com/kijai/ComfyUI-WanAnimatePreprocess.git"; Name = "ComfyUI-WanAnimatePreprocess" },
    @{ Url = "https://github.com/kijai/ComfyUI-KJNodes.git"; Name = "ComfyUI-KJNodes" },
    @{ Url = "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git"; Name = "ComfyUI-VideoHelperSuite" }
  )
  foreach ($n in $Nodes) {
    $Dest = Join-Path $CustomDir $n.Name
    if (-not (Test-Path $Dest)) {
      git clone --depth 1 $n.Url $Dest
      $Req = Join-Path $Dest "requirements.txt"
      if (Test-Path $Req) { & $VenvPip install -r $Req }
    }
  }
  & $VenvPip install onnx gguf
}

if ($DownloadModels) {
  & $VenvPy (Join-Path $RootDir "scripts\download_models.py")
}

Write-Host "`nSetup complete! Run: python scripts\configure_keys.py" -ForegroundColor Green
