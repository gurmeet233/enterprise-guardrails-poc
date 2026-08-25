<#
.SYNOPSIS
    One-command local dev startup: Docker Desktop -> OPA -> policy pack
    seed/activate -> backend -> frontend.

.DESCRIPTION
    Safe to re-run: each step checks whether its service is already
    reachable before starting it, so running this against an already-up
    stack just reports everything is fine rather than erroring on a
    port already in use. OPA's policy packs are the one exception —
    they're always re-seeded/re-activated, since OPA holds them only in
    memory and forgets them on every restart (a fresh OPA container looks
    "up" but has nothing loaded); the backend itself also re-activates them
    on its own startup (see `backend/main.py`), so this step is a backstop
    for when OPA restarts without the backend restarting too.

    Input Guardrail (Prompt Guard) uses Hugging Face's free Inference API
    by default (see `.env`'s `PROMPT_GUARD_API_BASE_URL`), not the local
    `local-prompt-guard/` server — nothing to start for it here. Run that
    server yourself only if you've deliberately switched `.env` to point at
    `http://localhost:8090/` instead.

    Jaeger is started before the backend, not just eventually — the OTLP
    exporter (`backend/observability/tracing.py`) does retry per export
    batch (each request's spans get their own fresh export attempt, so it
    self-heals once Jaeger is reachable, no backend restart needed), but
    every export attempt while Jaeger is down logs a full ERROR-level
    stack trace — noisy enough on every single request that it's worth
    just not racing the two in the first place.

    The backend is started with `--host 0.0.0.0`, not uvicorn's default
    `127.0.0.1` — needed for `docker/prometheus/prometheus.yml` to reach it
    at `host.docker.internal:8000` from inside the Prometheus container (if
    you bring that optional stack up with
    `docker compose up -d prometheus alertmanager grafana`; not started by
    this script, since it's genuinely optional metrics/dashboards, not part
    of the core guardrail pipeline). `ALLOWED_HOSTS` in `.env` needs
    `host.docker.internal` too, or `TrustedHostMiddleware` 400s the scrape.

.EXAMPLE
    .\scripts\start-dev.ps1
#>

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot
. "$PSScriptRoot\lib\http-wait.ps1"

# --- 1. Docker Desktop ---
Write-Host "==> Docker Desktop"
docker ps > $null 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "    Starting Docker Desktop..."
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    $ready = $false
    $elapsed = 0
    while (-not $ready -and $elapsed -lt 90) {
        docker ps > $null 2>&1
        if ($LASTEXITCODE -eq 0) { $ready = $true } else { Start-Sleep -Seconds 3; $elapsed += 3 }
    }
    if (-not $ready) {
        Write-Error "Docker daemon did not become ready within 90s. Start Docker Desktop manually and re-run this script."
        exit 1
    }
    Write-Host "    Docker daemon is ready."
} else {
    Write-Host "    Already running."
}

# --- 2. OPA ---
Write-Host "==> OPA"
docker compose up -d opa
if (-not (Wait-ForHttp -Url "http://localhost:8181/health" -TimeoutSeconds 30 -Label "OPA")) { exit 1 }
Write-Host "    Up at http://localhost:8181"

# --- 3. Jaeger ---
Write-Host "==> Jaeger"
docker compose up -d jaeger
if (-not (Wait-ForHttp -Url "http://localhost:16686/" -TimeoutSeconds 30 -Label "Jaeger")) { exit 1 }
Write-Host "    Up at http://localhost:16686"

# --- 4. Backend ---
Write-Host "==> Backend"
if (Test-Http "http://localhost:8000/api/v1/health") {
    Write-Host "    Already running."
} else {
    Write-Host "    Starting in a new window..."
    Start-Process powershell -ArgumentList @(
        "-NoExit", "-Command",
        "Set-Location '$repoRoot'; uv run --project backend uvicorn backend.main:app --reload --app-dir . --host 0.0.0.0 --port 8000"
    )
    if (-not (Wait-ForHttp -Url "http://localhost:8000/api/v1/health" -TimeoutSeconds 40 -Label "Backend")) { exit 1 }
}
Write-Host "    Up at http://localhost:8000"

# --- 5. Policy packs — always re-seed/re-activate, OPA forgets on restart ---
Write-Host "==> Policy packs (seed + activate against OPA)"
& "$PSScriptRoot\seed-policy-packs.ps1"

# --- 6. Frontend ---
Write-Host "==> Frontend"
if (Test-Http "http://localhost:5173") {
    Write-Host "    Already running."
} else {
    Write-Host "    Starting in a new window..."
    Start-Process powershell -ArgumentList @(
        "-NoExit", "-Command",
        "Set-Location '$repoRoot\frontend'; npm run dev"
    )
}

Write-Host ""
Write-Host "All set:"
Write-Host "  Backend:  http://localhost:8000/api/v1/health"
Write-Host "  Frontend: http://localhost:5173"
Write-Host "  OPA:      http://localhost:8181"
Write-Host "  Jaeger:   http://localhost:16686"
