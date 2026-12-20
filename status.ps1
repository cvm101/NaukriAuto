<#  Shortcut for:  .venv\Scripts\python.exe status.py
    Usage:  .\status.ps1                                                    #>

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing. Run install.ps1 first." }
& $python (Join-Path $PSScriptRoot "status.py") @args
exit $LASTEXITCODE
