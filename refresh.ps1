<#  Shortcut for:  .venv\Scripts\python.exe run_refresh.py
    Usage:  .\refresh.ps1 --headed --dry-run                                #>

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing. Run install.ps1 first." }
& $python (Join-Path $PSScriptRoot "run_refresh.py") @args
exit $LASTEXITCODE
