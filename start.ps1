# Start all Local AI services in one go
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "  Starting Local AI Assistant (Ollama + BE + FE)" -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan

# 1. Check Ollama
try {
    $resp = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -Method Get -TimeoutSec 2 -ErrorAction Stop
    Write-Host "[AI] Ollama service is already online." -ForegroundColor Green
} catch {
    Write-Host "[AI] Starting Ollama in background..." -ForegroundColor Yellow
    Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Minimized
    Start-Sleep -Seconds 2
}

# 2. Check and start Backend
$bePort = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if (-not $bePort) {
    Write-Host "[BE] Starting FastAPI Backend on port 8000..." -ForegroundColor Yellow
    Start-Process -FilePath "cmd.exe" -ArgumentList '/k title LocalAI-Backend && call venv\Scripts\activate && uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000' -WorkingDirectory $ScriptDir
} else {
    Write-Host "[BE] Backend is already running on port 8000." -ForegroundColor Green
}

# 3. Check and start Frontend
$fePort = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue
if (-not $fePort) {
    Write-Host "[FE] Starting Next.js Frontend on port 3000..." -ForegroundColor Yellow
    Start-Process -FilePath "cmd.exe" -ArgumentList '/k title LocalAI-Frontend && call npm run dev' -WorkingDirectory (Join-Path $ScriptDir "frontend")
} else {
    Write-Host "[FE] Frontend is already running on port 3000." -ForegroundColor Green
}

Write-Host "========================================================" -ForegroundColor Green
Write-Host " All services started!" -ForegroundColor Green
Write-Host " - Frontend: http://localhost:3000" -ForegroundColor White
Write-Host " - Backend:  http://localhost:8000" -ForegroundColor White
Write-Host " - Stop:     Run .\stop.ps1 or stop.bat" -ForegroundColor White
Write-Host "========================================================" -ForegroundColor Green
