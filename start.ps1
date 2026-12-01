param([switch]$InstallOnly)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}
$requirementsHash = (Get-FileHash -LiteralPath 'requirements.txt' -Algorithm SHA256).Hash
$stampPath = '.venv\requirements.sha256'
$installedHash = if (Test-Path -LiteralPath $stampPath) { (Get-Content -LiteralPath $stampPath -Raw).Trim() } else { '' }
if ($installedHash -ne $requirementsHash) {
    & '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Could not install dependencies. Ask IT to check internet access.' }
    Set-Content -LiteralPath $stampPath -Value $requirementsHash -Encoding ASCII
}
if ($InstallOnly) { return }
Write-Host 'Open http://127.0.0.1:8787 — press Ctrl+C to stop.'
& '.\.venv\Scripts\python.exe' app.py
