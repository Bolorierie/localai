# Stop all Local AI services cleanly
Write-Host "========================================================" -ForegroundColor Yellow
Write-Host "  Stopping Local AI Assistant Services..." -ForegroundColor Yellow
Write-Host "========================================================" -ForegroundColor Yellow

# Kill processes on port 8000
$beConns = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue
if ($beConns) {
    $pids = $beConns | Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($p in $pids) {
        if ($p -gt 0) {
            Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
            Write-Host "  Stopped Backend PID: $p" -ForegroundColor Green
        }
    }
}

# Kill processes on port 3000
$feConns = Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue
if ($feConns) {
    $pids = $feConns | Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($p in $pids) {
        if ($p -gt 0) {
            Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
            Write-Host "  Stopped Frontend PID: $p" -ForegroundColor Green
        }
    }
}

# Close any labeled terminal windows
Get-Process cmd -ErrorAction SilentlyContinue | Where-Object { 
    $_.MainWindowTitle -match "LocalAI-Backend" -or $_.MainWindowTitle -match "LocalAI-Frontend" 
} | Stop-Process -Force -ErrorAction SilentlyContinue

Write-Host "========================================================" -ForegroundColor Green
Write-Host "  All services stopped." -ForegroundColor Green
Write-Host "========================================================" -ForegroundColor Green
