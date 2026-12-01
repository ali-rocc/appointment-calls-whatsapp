$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$appPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$allPython = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'")
$appParents = @($allPython | Where-Object {
    $_.ExecutablePath -eq $appPython -and $_.CommandLine -match '\sapp\.py\s*$'
})
$appParentIds = @($appParents | ForEach-Object { $_.ProcessId })
$appChildren = @($allPython | Where-Object {
    $_.ParentProcessId -in $appParentIds -and $_.CommandLine -match '\sapp\.py\s*$'
})
$wasRunning = $appParents.Count -gt 0
# Refuse to interrupt live calls before stopping this app's verified processes.
& $appPython -c "import sqlite3,sys; c=sqlite3.connect('file:data/calls.sqlite3?mode=ro',uri=True); active=c.execute('SELECT count(*) FROM calls WHERE status IN (?,?,?,?,?)',('submitting','submitted','awaiting-connect','awaiting-entry','closing')).fetchone()[0]; print('Wait for active calls to finish.' if active else 'No active calls.'); sys.exit(1 if active else 0)"
if ($LASTEXITCODE -ne 0) { throw 'Database cleanup stopped; nothing was deleted.' }
foreach ($appProcess in @($appChildren) + @($appParents)) {
    Stop-Process -Id $appProcess.ProcessId -ErrorAction SilentlyContinue
}
try {
    & $appPython (Join-Path $PSScriptRoot 'clean_database.py') --yes
    if ($LASTEXITCODE -ne 0) { throw 'Database cleanup did not complete. See the error above.' }
} finally {
    if ($wasRunning) {
        Start-Process -FilePath $appPython -ArgumentList 'app.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'app.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'app.stderr.log')
    }
}
