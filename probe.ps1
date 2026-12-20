<#  Shortcut for the read-only probes.

      .\probe.ps1           records the job list across all four tabs
      .\probe.ps1 -Apply    records which cards expose an apply checkbox
      .\probe.ps1 -Chat     watches while YOU apply to one job by hand, and
                            records how the question panel is built

    None of these submit anything. -Apply hovers cards, which is the only way
    the JavaScript-rendered checkbox appears. -Chat clicks nothing at all:
    every action in that one is yours.                                        #>
param(
    [switch]$Apply,
    [switch]$Chat
)

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing. Run install.ps1 first." }

$script = "probe_jobs.py"
if ($Apply) { $script = "probe_apply.py" }
if ($Chat)  { $script = "probe_chat.py" }

& $python (Join-Path $PSScriptRoot $script)
exit $LASTEXITCODE
