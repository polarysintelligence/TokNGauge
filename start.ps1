# TokNGauge - Windows launcher
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$port = if ($env:TOKNGAUGE_PORT) { $env:TOKNGAUGE_PORT } else { "8770" }

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# Recreate the venv if it's missing or was created on another OS (e.g. Linux,
# in which case it has bin/ instead of Scripts/ and python.exe is absent).
if (-not (Test-Path $venvPython)) {
    if (Test-Path ".venv") {
        Write-Host "Existing .venv is not a Windows virtualenv - recreating..."
        Remove-Item -Recurse -Force ".venv"
    }
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}

Write-Host "Installing dependencies..."
& $venvPython -m pip install -q --upgrade pip
& $venvPython -m pip install -q -r requirements.txt

# If the port is taken, server.py says so and exits: it reuses a running
# TokNGauge and never kills another program.
Write-Host "Starting TokNGauge on http://localhost:$port ..."
& $venvPython server.py
exit $LASTEXITCODE
