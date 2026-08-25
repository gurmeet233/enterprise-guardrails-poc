<#
.SYNOPSIS
    Waits for the backend and OPA to both be reachable, then seeds (if
    needed) and (always) re-activates all 4 policy packs.

.DESCRIPTION
    Safe to run standalone, independent of how the backend/OPA were
    started — used by scripts/start-dev.ps1, and directly as a VS Code
    task (see .vscode/tasks.json) for people who want dev services running
    as separate integrated-terminal panels instead of standalone windows.

    Always re-activates, even if the packs already exist in the database —
    OPA holds activated policies only in memory and forgets them on every
    restart, so "the PolicyPack rows exist" doesn't mean "OPA currently has
    them loaded."
#>

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot
. "$PSScriptRoot\lib\http-wait.ps1"

Write-Host "==> Waiting for backend and OPA..."
if (-not (Wait-ForHttp -Url "http://localhost:8000/api/v1/health" -TimeoutSeconds 60 -Label "Backend")) { exit 1 }
if (-not (Wait-ForHttp -Url "http://localhost:8181/health" -TimeoutSeconds 60 -Label "OPA")) { exit 1 }

Write-Host "==> Seeding policy packs (skips any that already exist)..."
uv run --project backend python -m backend.scripts.seed_policy_packs | Out-Null

Write-Host "==> Activating policy packs against OPA..."
$packs = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/policy-packs"
foreach ($pack in $packs) {
    Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/v1/policy-packs/$($pack.id)/activate" | Out-Null
    Write-Host "    Activated: $($pack.category)"
}
Write-Host "Done."
