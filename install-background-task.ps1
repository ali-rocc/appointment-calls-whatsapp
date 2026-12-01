# Run once as the same Windows user who saved the encrypted provider credentials.
# Uses interactive logon; no Windows password is requested or stored.
$ErrorActionPreference = 'Stop'
$taskName = 'Maqsam Appointment Reminder Worker'
$launcherPath = Join-Path $PSScriptRoot 'launch.ps1'
if (-not (Test-Path -LiteralPath $launcherPath)) { throw 'App launcher was not found.' }
$operatorWindowsUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -WindowStyle Hidden -File "' + $launcherPath + '" -Background') -WorkingDirectory $PSScriptRoot
$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User $operatorWindowsUser
$riyadhTimeZone = [TimeZoneInfo]::FindSystemTimeZoneById('Arab Standard Time')
$riyadhStartupTime = [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $riyadhTimeZone).Date.AddHours(11).AddMinutes(55)
$localStartupTime = [TimeZoneInfo]::ConvertTime($riyadhStartupTime, $riyadhTimeZone, [TimeZoneInfo]::Local)
$dailyTrigger = New-ScheduledTaskTrigger -Daily -At $localStartupTime
$taskPrincipal = New-ScheduledTaskPrincipal -UserId $operatorWindowsUser -LogonType Interactive -RunLevel Limited
$taskSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
$taskDefinition = New-ScheduledTask -Action $taskAction -Trigger @($logonTrigger, $dailyTrigger) -Principal $taskPrincipal -Settings $taskSettings -Description 'Starts the local appointment app quietly at logon and before noon. The PC must be on and this Windows user logged in.'
Register-ScheduledTask -TaskName $taskName -InputObject $taskDefinition -Force | Out-Null
Write-Host 'Background startup installed. Keep this Windows user logged in and the PC online before noon. This task does not power on a shut-down PC.'
