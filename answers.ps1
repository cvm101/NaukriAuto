<#  Shortcut for:  .venv\Scripts\python.exe answer_bank.py
    Edits answers.json on this machine only. Touches no job portal.

      .\answers.ps1                 what is filled in, what is not
      .\answers.ps1 -Fill           fill the empty facts one at a time
      .\answers.ps1 -Set 'notice_period=60 days'
      .\answers.ps1 -Ask 'Are you willing to relocate to Bengaluru?'
      .\answers.ps1 -Learn 'Do you know Bash?=Basic working knowledge'
      .\answers.ps1 -Skill 'react=1 year 2 months', 'kafka=No experience'
      .\answers.ps1 -ForgetSkill 'react'
#>
param(
    [switch]$Fill,
    [string[]]$Learn,
    [string[]]$Skill,
    [string[]]$ForgetSkill,
    [string[]]$Set,
    [string]$Ask
)

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing. Run install.ps1 first." }

$argv = @()
if ($Fill) { $argv += "--fill" }
foreach ($pair in $Set) { $argv += @("--set", $pair) }
foreach ($pair in $Learn) { $argv += @("--learn", $pair) }
foreach ($pair in $Skill) { $argv += @("--skill", $pair) }
foreach ($name in $ForgetSkill) { $argv += @("--forget-skill", $name) }
if ($Ask) { $argv += @("--ask", $Ask) }

& $python (Join-Path $PSScriptRoot "answer_bank.py") @argv
exit $LASTEXITCODE
