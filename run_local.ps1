# Starts Rent & Drive Backend (port 8000) and Frontend (port 5500) locally using Python only.
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating Python virtual environment..."
    python -m venv (Join-Path $RepoRoot ".venv")
    & (Join-Path $RepoRoot ".venv\Scripts\pip.exe") install -r (Join-Path $RepoRoot "backend\requirements.txt")
}

Write-Host "Starting FastAPI Backend on http://127.0.0.1:8000 ..."
$BackendJob = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory (Join-Path $RepoRoot "backend") `
    -PassThru

Write-Host "Starting Frontend Static Server on http://127.0.0.1:5500 ..."
$FrontendJob = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "http.server", "5500", "--bind", "127.0.0.1" `
    -WorkingDirectory (Join-Path $RepoRoot "frontend") `
    -PassThru

Write-Host ""
Write-Host "Rent & Drive is running locally!" -ForegroundColor Green
Write-Host "  Frontend : http://127.0.0.1:5500"
Write-Host "  API Docs : http://127.0.0.1:8000/docs"
Write-Host ""
Write-Host "Press Enter to stop both servers..."
Read-Host | Out-Null

Stop-Process -Id $BackendJob.Id, $FrontendJob.Id -ErrorAction SilentlyContinue
Write-Host "Stopped local servers."
