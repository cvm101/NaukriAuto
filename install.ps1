#requires -Version 5.1
<#
    Creates a local virtual environment and installs Playwright + Chromium.
    Run once:  powershell -ExecutionPolicy Bypass -File .\install.ps1
#>

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $python)) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    & py -3.12 -m venv $venv
}

Write-Host "Installing Python packages..." -ForegroundColor Cyan
& $python -m pip install --upgrade pip --quiet
& $python -m pip install -r (Join-Path $root "requirements.txt")

# Keep the browser inside the project so scheduled tasks and plain terminals
# resolve the same Chromium regardless of any inherited environment variable.
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $root "browsers"

Write-Host "Downloading the Chromium browser Playwright drives..." -ForegroundColor Cyan
& $python -m playwright install chromium

& $python -c "import sys; sys.path.insert(0, r'$root'); from refresher.sync import ensure_merge_driver; ensure_merge_driver()"

Write-Host ""
Write-Host "Done. Next step - sign in once:" -ForegroundColor Green
Write-Host "  .venv\Scripts\python.exe login_setup.py"
