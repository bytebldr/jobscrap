# One-command local installer for the full self-hosted JobScrap backend (Windows PowerShell).
$ErrorActionPreference = "Stop"

Set-Location -Path $PSScriptRoot

Write-Host "==> Creating virtual environment (.venv)..."
python -m venv .venv

Write-Host "==> Installing JobScrap full backend (.[api])..."
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip | Out-Null
& ".\.venv\Scripts\pip.exe" install -e ".[api]"

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "==> Created .env from .env.example"
}

Write-Host "==> Verifying employer catalog..."
& ".\.venv\Scripts\jobscrap.exe" catalog --stats

Write-Host ""
Write-Host "Done! Start your local JobScrap backend with:"
Write-Host "  .\.venv\Scripts\jobscrap.exe serve --host 127.0.0.1 --port 8000"
Write-Host "Or sync Tier 1 companies first and then serve:"
Write-Host "  .\.venv\Scripts\jobscrap.exe serve --sync-tier 1 --port 8000"
Write-Host "API docs will be available at: http://127.0.0.1:8000/docs"
