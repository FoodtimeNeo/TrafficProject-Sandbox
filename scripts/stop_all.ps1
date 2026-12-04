<#
.SYNOPSIS
    Gracefully terminates all TRANS_SANDBOX processes (Godot, Backend, FFmpeg workers, MediaMTX, Console).
#>
$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $Root "logs\pids.json"

if (Test-Path $PidFile) {
    $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
    foreach ($prop in $pids.PSObject.Properties) {
        $procId = [int]$prop.Value
        if ($procId -gt 0) {
            Write-Host "Stopping $($prop.Name) (PID $procId)..." -ForegroundColor Yellow
            taskkill /PID $procId /T /F 2>$null | Out-Null
        }
    }
    Remove-Item $PidFile -Force
}

# Cleanup any lingering sandbox ffmpeg RTSP publishers targeting localhost:8554
Get-CimInstance Win32_Process -Filter "Name='ffmpeg.exe'" | Where-Object {
    $_.CommandLine -match "rtsp://127\.0\.0\.1:8554/cam"
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
}

# Safety net: stop any orphaned venv/uvicorn/mediamtx/vite children still listening on sandbox ports
$portPids = (Get-NetTCPConnection -LocalPort 8000,9100,8554,5173 -State Listen -ErrorAction SilentlyContinue).OwningProcess | Select-Object -Unique
foreach ($opid in $portPids) {
    if ($opid -gt 4) {
        taskkill /PID $opid /T /F 2>$null | Out-Null
    }
}

Write-Host "All TRANS_SANDBOX services stopped cleanly." -ForegroundColor Green
