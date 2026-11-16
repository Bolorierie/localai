@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ========================================================
echo   Starting Local AI Assistant (Ollama + BE + FE)
echo ========================================================

:: 1. Check if Ollama is running, launch if not
curl.exe -s http://127.0.0.1:11434/api/tags >nul 2>&1
if %errorlevel% neq 0 (
    echo [AI] Starting Ollama server in background...
    start "Ollama" /min ollama serve
    ping -n 3 127.0.0.1 >nul
) else (
    echo [AI] Ollama service is already online.
)

:: 2. Launch FastAPI Backend
echo [BE] Starting FastAPI Backend on http://127.0.0.1:8000...
start "LocalAI-Backend" /D "%~dp0" cmd /k "title LocalAI-Backend && call venv\Scripts\activate && uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000"

:: 3. Launch Next.js Frontend
echo [FE] Starting Next.js Frontend on http://localhost:3000...
start "LocalAI-Frontend" /D "%~dp0frontend" cmd /k "title LocalAI-Frontend && call npm run dev"

echo.
echo ========================================================
echo  All services are running!
echo  - Frontend: http://localhost:3000
echo  - Backend:  http://localhost:8000 (Docs: /docs)
echo  - Ollama:   http://127.0.0.1:11434
echo.
echo  To shut down everything, run: stop.bat
echo ========================================================
