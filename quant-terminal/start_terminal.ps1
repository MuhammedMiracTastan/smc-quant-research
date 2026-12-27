# Tarih / Saat: 2026-12-17 22:30 (+03:00)
# Quant & SMC Terminali — Tek Tik Baslatici (Backend FastAPI + Frontend Vite React)

$ErrorActionPreference = "Stop"

$RootDir = $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$NpmFound = Get-Command npm -ErrorAction SilentlyContinue
if ($NpmFound) {
    $NpmCmd = $NpmFound.Source
    $NodeDir = Split-Path -Parent $NpmCmd
} else {
    $NodeDir = Join-Path $env:ProgramFiles "nodejs"
    $NpmCmd = Join-Path $NodeDir "npm.cmd"
}

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend .venv bulunamadi: $VenvPython"
    exit 1
}
if (-not (Test-Path $NpmCmd)) {
    Write-Error "npm.cmd bulunamadi: $NpmCmd"
    exit 1
}

Write-Host "[1/3] FastAPI Backend baslatiliyor (http://127.0.0.1:8000)..." -ForegroundColor Cyan
$BackendCmd = "Set-Location '$BackendDir'; & '$VenvPython' -m uvicorn main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $BackendCmd

Write-Host "[2/3] Vite + React Frontend baslatiliyor (http://127.0.0.1:5173)..." -ForegroundColor Cyan
$FrontendCmd = "`$env:Path = '$NodeDir;' + `$env:Path; Set-Location '$FrontendDir'; & '$NpmCmd' run dev"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $FrontendCmd

Write-Host "[3/3] Sunucularin hazirlanmasi bekleniyor..." -ForegroundColor Yellow
Start-Sleep -Seconds 3
Start-Process "http://127.0.0.1:5173"

Write-Host "Quant & SMC Terminali acildi! Tarayici acilmadiysa http://127.0.0.1:5173 adresine gidin." -ForegroundColor Green
