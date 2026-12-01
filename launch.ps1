param([switch]$Background)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$appPort = if ($env:PORT) { [int]$env:PORT } else { 8787 }
$appAddress = "http://127.0.0.1:$appPort"
$launcherLock = New-Object System.Threading.Mutex($false, 'Local\MaqsamAppointmentsLauncher')
$lockTaken = $false
try {
    $lockTaken = $launcherLock.WaitOne(0)
    if (-not $lockTaken) { exit }
    $healthy = $false
    try {
        $health = Invoke-RestMethod -Uri "$appAddress/public/health" -TimeoutSec 2
        $healthy = $health.service -eq 'maqsam-call-lab'
    } catch { }
    if (-not $healthy) {
        & (Join-Path $PSScriptRoot 'start.ps1') -InstallOnly
        $appPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
        Start-Process -FilePath $appPython -ArgumentList 'app.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'app.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'app.stderr.log')
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            Start-Sleep -Milliseconds 500
            try {
                $health = Invoke-RestMethod -Uri "$appAddress/public/health" -TimeoutSec 2
                if ($health.service -eq 'maqsam-call-lab') { $healthy = $true; break }
            } catch { }
        }
    }
    if (-not $healthy) { throw 'Appointment Calls could not start. Ask IT to check app.stderr.log and port 8787.' }
    if (-not $Background) { Start-Process $appAddress }
} catch {
    if ($Background) { throw }
    $popup = New-Object -ComObject WScript.Shell
    $null = $popup.Popup("Could not open Appointment Calls. Please contact IT.`n`n$($_.Exception.Message)", 0, 'Appointment Calls', 16)
} finally {
    if ($lockTaken) { $launcherLock.ReleaseMutex() }
    $launcherLock.Dispose()
}
