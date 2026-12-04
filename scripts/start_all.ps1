<#
.SYNOPSIS
    Starts all 4 layers of TRANS_SANDBOX cleanly with health checks and PID tracking:
      1. MediaMTX (RTSP :8554 / WebRTC :8889)
      2. FastAPI Control + Ground Truth + 30-Channel FFmpeg Stream Gateway (:8000 / TCP :9100)
      3. Godot 4.7.2 Vulkan 3D Realistic Traffic Sandbox
      4. React Web Command Console (:5173)
#>
param(
    [switch]$NoConsole,
    [switch]$NoGodot
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Cfg = Get-Content (Join-Path $Root "config\runtime_paths.json") -Raw | ConvertFrom-Json
$LogsDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

$pids = @{}

Write-Host "=== [1/4] Starting MediaMTX (:8554 RTSP / :8889 WebRTC) ===" -ForegroundColor Cyan
$mtxCfg = Join-Path $Root "config\mediamtx.yml"
$mtxProc = Start-Process -FilePath $Cfg.mediamtx_exe `
    -ArgumentList "`"$mtxCfg`"" `
    -WorkingDirectory (Split-Path $Cfg.mediamtx_exe) `
    -RedirectStandardOutput (Join-Path $LogsDir "mediamtx.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "mediamtx.err.log") `
    -WindowStyle Hidden -PassThru
$pids["mediamtx"] = $mtxProc.Id
Start-Sleep -Seconds 1

Write-Host "=== [2/4] Starting FastAPI Backend & 30-Ch Stream Gateway (:8000 / TCP :9100) ===" -ForegroundColor Cyan
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
$beProc = Start-Process -FilePath $venvPy `
    -ArgumentList "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "$($Cfg.ports.backend_http)" `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogsDir "backend.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "backend.err.log") `
    -WindowStyle Hidden -PassThru
$pids["backend"] = $beProc.Id

# Wait for backend health
$ready = $false
for ($i = 0; $i -lt 25; $i++) {
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$($Cfg.ports.backend_http)/api/health" -TimeoutSec 2
        if ($h.status -eq "ok") { $ready = $true; break }
    } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $ready) { throw "Backend failed to start on port $($Cfg.ports.backend_http). Check logs\backend.err.log" }
Write-Host "    Backend healthy!" -ForegroundColor Green

if (-not $NoGodot) {
    Write-Host "=== [3/4] Starting Godot 4.7.2 Vulkan 3D Traffic Sandbox ===" -ForegroundColor Cyan
    $godotProj = Join-Path $Root "godot_sandbox"
    $gProc = Start-Process -FilePath $Cfg.godot_console_exe `
        -ArgumentList "--path", "`"$godotProj`"" `
        -WorkingDirectory $godotProj `
        -RedirectStandardOutput (Join-Path $LogsDir "godot.out.log") `
        -RedirectStandardError (Join-Path $LogsDir "godot.err.log") `
        -PassThru
    $pids["godot"] = $gProc.Id
}

if (-not $NoConsole) {
    Write-Host "=== [4/4] Starting React Web Command Console (:5173) ===" -ForegroundColor Cyan
    $consoleDir = Join-Path $Root "console"
    $cProc = Start-Process -FilePath "npm.cmd" `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $consoleDir `
        -RedirectStandardOutput (Join-Path $LogsDir "console.out.log") `
        -RedirectStandardError (Join-Path $LogsDir "console.err.log") `
        -WindowStyle Hidden -PassThru
    $pids["console"] = $cProc.Id
}

$pids | ConvertTo-Json | Set-Content (Join-Path $LogsDir "pids.json") -Encoding UTF8

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host " TRANS_SANDBOX STARTED SUCCESSFULLY!" -ForegroundColor Green
Write-Host "  - Web Console : http://127.0.0.1:5173" -ForegroundColor White
Write-Host "  - Backend API : http://127.0.0.1:8000/docs" -ForegroundColor White
Write-Host "  - 30x RTSP    : rtsp://127.0.0.1:8554/cam01 .. cam30" -ForegroundColor White
Write-Host "  - 30x WebRTC  : http://127.0.0.1:8889/cam01 .. cam30" -ForegroundColor White
Write-Host "  - Stop All    : .\scripts\stop_all.ps1" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Green
