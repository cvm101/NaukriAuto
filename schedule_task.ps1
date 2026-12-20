#requires -Version 5.1
<#
    Registers (or removes) the daily Windows scheduled task.

    Install:  powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1
    Change:   powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1 -Time 08:15
    Remove:   powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1 -Remove
#>

param(
    # One or more times a day. Two triggers on one task, so there is a single
    # thing to inspect or remove.
    [string[]]$Time = @("09:30"),
    [string]$TaskName = "ProfileRefresher",
    [switch]$Remove,
    # Refresh the profile date AND apply to jobs, rather than the date alone.
    [switch]$WithApply,
    # Run even while your Windows account is signed out. Uses S4U, so no
    # password is stored, but registering it usually needs an elevated prompt.
    [switch]$EvenWhenLoggedOff
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'." -ForegroundColor Yellow
    return
}

$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    throw "Virtual environment missing. Run install.ps1 first."
}

$script = if ($WithApply) {
    Join-Path $root "run_daily.py"
} else {
    Join-Path $root "run_refresh.py"
}

$action = New-ScheduledTaskAction -Execute $pythonw `
    -Argument "`"$script`" --scheduled" -WorkingDirectory $root

# Called through -File, "09:00,15:00" arrives as one string rather than two,
# so split it here instead of relying on PowerShell's own binding.
$times = $Time -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }
$trigger = @($times | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ })

# StartWhenAvailable catches up a run missed because the laptop was off.
# WakeToRun lets a sleeping machine wake itself for it.
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -WakeToRun `
    -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes $(if ($WithApply) { 90 } else { 30 }))

$register = @{
    TaskName    = $TaskName
    Action      = $action
    Trigger     = $trigger
    Settings    = $settings
    Force       = $true
    Description = if ($WithApply) {
        "Refreshes the Naukri and Instahyre profile update date, then applies to matching Naukri jobs and writes logs\last-run.txt."
    } else {
        "Daily micro-edit that refreshes the Naukri and Instahyre profile update date."
    }
}

if ($EvenWhenLoggedOff) {
    $register.Principal = New-ScheduledTaskPrincipal `
        -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
}

try {
    Register-ScheduledTask @register | Out-Null
}
catch {
    if ($EvenWhenLoggedOff) {
        Write-Warning "Could not register the signed-out variant: $($_.Exception.Message)"
        Write-Warning "Retry from an elevated PowerShell, or drop -EvenWhenLoggedOff."
        exit 1
    }
    throw
}

$mode = if ($EvenWhenLoggedOff) { "even while signed out" } else { "while you are signed in" }
$does = if ($WithApply) { "refresh + apply" } else { "refresh only" }
Write-Host "Scheduled '$TaskName' at $($times -join ' and ') daily ($does), $mode." -ForegroundColor Green
Write-Host "Adds up to 15 min random jitter, and catches up a run missed while the PC was off."
if ($WithApply) {
    Write-Host "A browser window will appear during the apply stage: Naukri's job" -ForegroundColor Yellow
    Write-Host "list serves nothing to a hidden browser, so it cannot run invisibly." -ForegroundColor Yellow
    Write-Host "Afterwards, read logs\last-run.txt for what went out and what it asked."
}
Write-Host ""
Write-Host "Verify:   Get-ScheduledTaskInfo -TaskName $TaskName"
Write-Host "Test now: Start-ScheduledTask -TaskName $TaskName"
