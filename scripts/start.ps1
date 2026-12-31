<#
.SYNOPSIS
  Launch VarCut Studio services on Windows (ComfyUI + FastAPI Worker + Next.js Web).
.EXAMPLE
  .\scripts\start.ps1
  .\scripts\start.ps1 -NoComfyUI
#>
param(
  [switch]$WithComfyUI,
  [switch]$NoComfyUI
)

$ErrorActionPreference = "Stop"
$ExistingPaths = ($env:Path -split ";") | Where-Object { $_ }
$SystemPaths = @(
  ([System.Environment]::GetEnvironmentVariable("Path", "Machine") -split ";")
  ([System.Environment]::GetEnvironmentVariable("Path", "User") -split ";")
) | Where-Object { $_ -and ($ExistingPaths -notcontains $_) }
if ($SystemPaths) { $env:Path = ($ExistingPaths + $SystemPaths) -join ";" }
$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$WorkerDir = Join-Path $RootDir "services\worker"
$WebDir = Join-Path $RootDir "apps\web"
$VenvPy = Join-Path $WorkerDir ".venv\Scripts\python.exe"
$VenvUvicorn = Join-Path $WorkerDir ".venv\Scripts\uvicorn.exe"

if (-not (Test-Path $VenvUvicorn)) {
  throw "Worker venv not found at $VenvUvicorn. Run .\scripts\setup.ps1 first."
}

$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
  Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { return }
    $parts = $line.Split("=", 2)
    $k = $parts[0].Trim()
    $rawVal = $parts[1].Trim()
    if (($rawVal.StartsWith('"') -and $rawVal.EndsWith('"')) -or ($rawVal.StartsWith("'") -and $rawVal.EndsWith("'"))) {
      $v = $rawVal.Substring(1, [Math]::Max(0, $rawVal.Length - 2))
    } else {
      $v = ($rawVal -split '\s+#', 2)[0].Trim()
    }
    if (-not [Environment]::GetEnvironmentVariable($k)) {
      [Environment]::SetEnvironmentVariable($k, $v, "Process")
    }
  }
}

$VarCutMode = if ($env:VARCUT_MODE) { $env:VARCUT_MODE } else { "hybrid" }
if ($env:HF_HOME) {
  $hfAnchor = [System.IO.Path]::GetPathRoot($env:HF_HOME)
  if ($hfAnchor -and -not (Test-Path $hfAnchor)) {
    $fallbackHf = Join-Path $RootDir "runtime\.hf_cache"
    New-Item -ItemType Directory -Force -Path $fallbackHf | Out-Null
    $env:HF_HOME = $fallbackHf
    Write-Host "[INFO] HF_HOME drive unavailable; using $fallbackHf" -ForegroundColor Yellow
  }
}
$ComfyUrl = if ($env:COMFYUI_URL) { $env:COMFYUI_URL.TrimEnd('/') } else { "http://127.0.0.1:8188" }
$IsLocalComfy = $false
try {
  $u = [Uri]$ComfyUrl
  $IsLocalComfy = ($u.Scheme -eq "http") -and ($u.Host -in @("127.0.0.1", "localhost")) -and ($u.Port -eq 8188)
} catch {}
$ComfyMain = Join-Path $RootDir "runtime\ComfyUI\main.py"

$Procs = @()
try {
  $ComfyProc = $null
  if (-not $NoComfyUI -and ($VarCutMode -eq "free_local" -or $VarCutMode -eq "hybrid" -or $WithComfyUI)) {
    $ComfyUp = $false
    try {
      $resp = Invoke-WebRequest -Uri "$ComfyUrl/system_stats" -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
      if ($resp.StatusCode -eq 200) { $ComfyUp = $true }
    } catch {}

    if ($ComfyUp) {
      Write-Host "[OK] ComfyUI online at $ComfyUrl" -ForegroundColor Green
    } elseif (-not $IsLocalComfy -and -not $WithComfyUI) {
      Write-Host "[INFO] COMFYUI_URL=$ComfyUrl points to a remote/tunneled server; skipping local ComfyUI startup." -ForegroundColor Cyan
    } elseif (Test-Path $ComfyMain) {
      $ComfyArgs = @("`"$ComfyMain`"", "--listen", "127.0.0.1", "--port", "8188", "--disable-mmap")
      Write-Host "Starting ComfyUI at $ComfyUrl..."
      $ComfyProc = Start-Process -FilePath $VenvPy -ArgumentList $ComfyArgs -WorkingDirectory (Split-Path $ComfyMain) -NoNewWindow -PassThru
      $Procs += $ComfyProc
    } else {
      Write-Host "[INFO] ComfyUI not found at $ComfyMain (using Cloud keys or FFmpeg Dry-Run preview)." -ForegroundColor Yellow
    }
  }

  Write-Host "Starting FastAPI worker on http://localhost:8000 ..."
  $WorkerArgs = @("app.main:app", "--app-dir", "`"$WorkerDir`"", "--host", "0.0.0.0", "--port", "8000", "--reload")
  $WorkerProc = Start-Process -FilePath $VenvUvicorn -ArgumentList $WorkerArgs -WorkingDirectory $WorkerDir -NoNewWindow -PassThru
  $Procs += $WorkerProc

  Write-Host "Starting Next.js Studio on http://localhost:3000 ..."
  $CmdExe = "$env:SystemRoot\System32\cmd.exe"
  $WebProc = Start-Process -FilePath $CmdExe -ArgumentList @("/c", "npm", "--prefix", "`"$WebDir`"", "run", "dev") -WorkingDirectory $RootDir -NoNewWindow -PassThru
  $Procs += $WebProc

  $ComfyRestarts = 0
  $ComfyMaxRestarts = 3
  $ComfyStartedAt = Get-Date
  while ($true) {
    Start-Sleep -Seconds 2
    if ($ComfyProc -and $ComfyProc.HasExited) {
      if (((Get-Date) - $ComfyStartedAt).TotalSeconds -ge 60) { $ComfyRestarts = 0 }
      if ($ComfyRestarts -lt $ComfyMaxRestarts) {
        $ComfyRestarts++
        $BackoffSec = 2 * $ComfyRestarts
        Write-Host "[WARN] ComfyUI exited (code $($ComfyProc.ExitCode)). Restart $ComfyRestarts/$ComfyMaxRestarts in ${BackoffSec}s..." -ForegroundColor Yellow
        Start-Sleep -Seconds $BackoffSec
        $ComfyArgs = @("`"$ComfyMain`"", "--listen", "127.0.0.1", "--port", "8188", "--disable-mmap")
        $ComfyStartedAt = Get-Date
        $ComfyProc = Start-Process -FilePath $VenvPy -ArgumentList $ComfyArgs -WorkingDirectory (Split-Path $ComfyMain) -NoNewWindow -PassThru
        $Procs = @($ComfyProc, $WorkerProc, $WebProc)
      } else {
        Write-Host "[WARN] ComfyUI crashed $ComfyMaxRestarts times; leaving worker & web online without ComfyUI." -ForegroundColor Red
        $ComfyProc = $null
        $Procs = @($WorkerProc, $WebProc)
      }
    }
    if ($WorkerProc.HasExited -or $WebProc.HasExited) {
      Write-Host "Core service exited (worker=$($WorkerProc.HasExited), web=$($WebProc.HasExited)). Stopping remaining services..." -ForegroundColor Yellow
      return
    }
  }
} finally {
  Write-Host "`nShutting down VarCut Studio services..."
  foreach ($p in $Procs) {
    if ($p -and -not $p.HasExited) {
      # Use taskkill /T so child node.exe / uvicorn reload workers are also stopped cleanly
      & taskkill.exe /PID $p.Id /T /F >$null 2>&1
    }
  }
}
