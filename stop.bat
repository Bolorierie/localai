@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ========================================================
echo   Stopping Local AI Assistant Services...
echo ========================================================

:: 1. Terminate processes listening or bound on port 8000 (Backend)
echo [1/3] Stopping Backend on port 8000...
for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr :8000') do (
    taskkill /f /t /pid %%a >nul 2>&1
)

:: 2. Terminate processes listening or bound on port 3000 (Frontend)
echo [2/3] Stopping Frontend on port 3000...
for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr :3000') do (
    taskkill /f /t /pid %%a >nul 2>&1
)

:: 3. Close titled windows if still open
echo [3/3] Closing terminal windows...
taskkill /FI "WINDOWTITLE eq LocalAI-Backend*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq LocalAI-Frontend*" /T /F >nul 2>&1

echo.
echo ========================================================
echo  All services stopped successfully!
echo ========================================================
ping -n 2 127.0.0.1 >nul
