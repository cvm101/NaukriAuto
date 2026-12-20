<#  Shortcut for:  .venv\Scripts\python.exe login_setup.py
    Usage:  .\login.ps1                                                     #>

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing. Run install.ps1 first." }
& $python (Join-Path $PSScriptRoot "login_setup.py") @args
exit $LASTEXITCODE
