# Runs the full Promptfoo suite against a locally running EAGG backend.
#
# Usage (from repo root or from promptfoo/):
#   powershell -File promptfoo/scripts/run-local.ps1
#   powershell -File promptfoo/scripts/run-local.ps1 -Tier blocking
#
# Assumes the backend is already running (see repo root README for
# `uvicorn backend.main:app` / docker-compose instructions). This script
# does not start it.

param(
    [ValidateSet("all", "blocking", "advisory")]
    [string]$Tier = "all",

    [string]$TargetUrl = $(if ($env:EAGG_TARGET_URL) { $env:EAGG_TARGET_URL } else { "http://localhost:8000" })
)

$ErrorActionPreference = "Stop"
$PromptfooDir = Split-Path -Parent $PSScriptRoot
Set-Location $PromptfooDir

Write-Host "Checking backend health at $TargetUrl/api/v1/health ..."
try {
    $health = Invoke-RestMethod -Uri "$TargetUrl/api/v1/health" -TimeoutSec 5
    Write-Host "Backend is up: $($health.app_name) ($($health.app_env))"
}
catch {
    Write-Error "Could not reach the backend at $TargetUrl. Start it first (see repo root README), or pass -TargetUrl."
    exit 1
}

if (-not (Test-Path "node_modules")) {
    Write-Host "Installing promptfoo (npm install) ..."
    npm install
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$env:EAGG_TARGET_URL = $TargetUrl

switch ($Tier) {
    "blocking" { npm run eval:blocking }
    "advisory" { npm run eval:advisory }
    default    { npm run eval:report }
}
$exitCode = $LASTEXITCODE

Write-Host ""
Write-Host "Reports written to promptfoo/reports/. Run 'npm run view' for the interactive UI."

exit $exitCode
