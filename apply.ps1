<#  Shortcut for:  .venv\Scripts\python.exe apply_jobs.py

      .\apply.ps1                    dry run - the plan, tab by tab
      .\apply.ps1 -Apply             really applies, all matches per tab
      .\apply.ps1 -Apply -PerTab 2   really applies, up to 2 per tab
      .\apply.ps1 -Apply -Limit 3    really applies, 3 in total then stops
      .\apply.ps1 -Apply -Batch 5    five ticked and applied in one click
      .\apply.ps1 -Log               what has been submitted so far
      .\apply.ps1 -Count             just the totals: how many, all-time and today

    Dry run is the default on purpose: an application cannot be withdrawn.
    The daily cap in config.json applies whatever you pass here.  #>
param(
    [switch]$Apply,
    [int]$Limit = 0,
    [int]$PerTab = 0,
    [int]$Batch = 0,
    [switch]$Log,
    [switch]$Count,
    [switch]$Headless,
    [switch]$NoSync,
    [switch]$NoTeach
)

$windowsPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$unixPython    = Join-Path $PSScriptRoot ".venv/bin/python"
if (Test-Path $windowsPython) {
    $python = $windowsPython
} elseif (Test-Path $unixPython) {
    # pwsh on macOS/Linux: the same venv, Unix layout.
    $python = $unixPython
} else {
    throw "Virtual environment missing. Run install.ps1 first."
}

$argv = @()
if ($Limit -gt 0)  { $argv += @("--limit", $Limit) }
if ($PerTab -gt 0) { $argv += @("--per-tab", $PerTab) }
if ($Batch -gt 0)  { $argv += @("--batch", $Batch) }
if ($Apply)    { $argv += "--apply" }
if ($Log)      { $argv += "--log" }
if ($Count)    { $argv += "--count" }
if ($Headless) { $argv += "--headless" }
if ($NoSync)   { $argv += "--no-sync" }
if ($NoTeach)  { $argv += "--no-teach" }

& $python (Join-Path $PSScriptRoot "apply_jobs.py") @argv
exit $LASTEXITCODE
