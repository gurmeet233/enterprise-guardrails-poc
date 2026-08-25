<#
.SYNOPSIS
    One-click, section-gated deployment for EAGG: OPA, backend (Cloud Run), frontend (Firebase Hosting).

.DESCRIPTION
    Asks a y/n question for each section up front, then runs only the
    sections you said yes to, in dependency order. If you skip a section
    whose output a later section needs (e.g. skip OPA but run Backend),
    the script looks the value up from whatever's already deployed
    instead of assuming it's blank.

    Config (project/region/service names) lives in one block right below
    this comment — edit there if you're deploying to a different project.

    Secrets are read straight from `.env` in this repo (never hardcoded
    in this script, never committed) and written to Secret Manager via a
    temp file, not a PowerShell pipe — piping a string to a native
    command's stdin appends a trailing newline in PowerShell, which is
    exactly what broke the Prompt Guard/Llama Guard/Langfuse keys the
    first time this was set up by hand.

.EXAMPLE
    .\deploy.ps1
#>

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# ============================== CONFIG ======================================

$ProjectId          = "gurmeets-learning"
$Region             = "us-central1"
$ArtifactRepo       = "eagg-images"
$OpaServiceName     = "eagg-opa"
$BackendServiceName = "eagg-backend"
$BackendSaName      = "eagg-backend-sa"
$BackendSaEmail     = "$BackendSaName@$ProjectId.iam.gserviceaccount.com"
$ImageBase          = "$Region-docker.pkg.dev/$ProjectId/$ArtifactRepo"

$EnvFile      = Join-Path $PSScriptRoot ".env"
$FrontendDir  = Join-Path $PSScriptRoot "frontend"
$FirebaseRc   = Join-Path $PSScriptRoot ".firebaserc"

# ============================== HELPERS =====================================

function Read-YesNo([string]$Prompt) {
    do {
        $resp = Read-Host "$Prompt (y/n)"
    } while ($resp -notmatch '^[YyNn]$')
    return $resp -match '^[Yy]$'
}

function Invoke-Checked([string]$Description) {
    if ($LASTEXITCODE -ne 0) {
        throw "FAILED: $Description (exit code $LASTEXITCODE)"
    }
}

function Test-CliLogin([string]$Tool, [string]$CheckCommand, [string]$LoginHint) {
    $account = Invoke-Expression $CheckCommand 2>$null
    if (-not $account) {
        throw "$Tool doesn't look logged in. Run '$LoginHint' yourself first (interactive), then re-run this script."
    }
}

function Get-EnvValue([string]$Key) {
    if (-not (Test-Path $EnvFile)) { throw ".env not found at $EnvFile" }
    $line = Get-Content $EnvFile | Where-Object { $_ -match "^$Key=" } | Select-Object -First 1
    if (-not $line) { throw "Key '$Key' not found in .env" }
    return ($line -split '=', 2)[1].Trim()
}

function Set-SecretVersion([string]$SecretName, [string]$Value) {
    $tmp = [System.IO.Path]::GetTempFileName()
    try {
        [System.IO.File]::WriteAllText($tmp, $Value)
        gcloud secrets describe $SecretName --project $ProjectId 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            gcloud secrets create $SecretName --data-file="$tmp" --project $ProjectId | Out-Null
        } else {
            gcloud secrets versions add $SecretName --data-file="$tmp" --project $ProjectId | Out-Null
        }
        Invoke-Checked "secret '$SecretName'"
    } finally {
        Remove-Item $tmp -ErrorAction SilentlyContinue
    }
    Write-Host "  Secret '$SecretName' updated."
}

function Get-ServiceUrl([string]$ServiceName) {
    $url = gcloud run services describe $ServiceName --region $Region --project $ProjectId --format="value(status.url)" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $url) { return $null }
    return $url.Trim()
}

# ============================== SECTION SELECTION ===========================

Write-Host "=== EAGG Deployment ===" -ForegroundColor Cyan
Write-Host "Answer y/n for each section below. Nothing runs until all questions are answered."
Write-Host ""

$runPrereqs  = Read-YesNo "1) Prerequisites and GCP project setup (enable APIs, Artifact Registry, docker auth)?"
$runIam      = Read-YesNo "2) Service account and IAM bindings for the backend?"
$runSecrets  = Read-YesNo "3) Secrets (create/update in Secret Manager from .env)?"
$runOpa      = Read-YesNo "4) Deploy OPA to Cloud Run?"
$runBackend  = Read-YesNo "5) Deploy backend to Cloud Run?"
$runFrontend = Read-YesNo "6) Deploy frontend to Firebase Hosting?"
$runVerify   = Read-YesNo "7) Verify the deployment (health check + sample chat)?"

Write-Host ""
Write-Host "Running selected sections..." -ForegroundColor Cyan
Write-Host ""

$OpaUrl = $null
$BackendUrl = $null
$FrontendUrl = $null

# ============================== 1. PREREQUISITES ============================

if ($runPrereqs) {
    Write-Host "--- 1) Prerequisites and GCP setup ---" -ForegroundColor Yellow
    Test-CliLogin "gcloud" "gcloud auth list --filter=status:ACTIVE --format='value(account)'" "gcloud auth login"

    gcloud config set project $ProjectId | Out-Null
    gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project $ProjectId
    Invoke-Checked "enable APIs"

    gcloud artifacts repositories describe $ArtifactRepo --location $Region --project $ProjectId 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        gcloud artifacts repositories create $ArtifactRepo --repository-format=docker --location=$Region --project $ProjectId
        Invoke-Checked "create Artifact Registry repo"
    } else {
        Write-Host "  Artifact Registry repo '$ArtifactRepo' already exists, skipping."
    }

    gcloud auth configure-docker "$Region-docker.pkg.dev" --quiet
    Invoke-Checked "configure docker auth"

    Write-Host "Done: Prerequisites" -ForegroundColor Green
    Write-Host ""
}

# ============================== 2. SERVICE ACCOUNT / IAM ====================

if ($runIam) {
    Write-Host "--- 2) Service account and IAM ---" -ForegroundColor Yellow

    gcloud iam service-accounts describe $BackendSaEmail --project $ProjectId 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        gcloud iam service-accounts create $BackendSaName --display-name="EAGG backend runtime" --project $ProjectId
        Invoke-Checked "create service account"
    } else {
        Write-Host "  Service account '$BackendSaEmail' already exists, skipping creation."
    }

    foreach ($role in @("roles/aiplatform.user", "roles/dlp.user", "roles/secretmanager.secretAccessor")) {
        gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$BackendSaEmail" --role="$role" --quiet | Out-Null
        Invoke-Checked "bind role $role"
        Write-Host "  Bound $role"
    }

    Write-Host "Done: Service account and IAM" -ForegroundColor Green
    Write-Host ""
}

# ============================== 3. SECRETS ==================================

if ($runSecrets) {
    Write-Host "--- 3) Secrets ---" -ForegroundColor Yellow

    Set-SecretVersion "PROMPT_GUARD_API_KEY" (Get-EnvValue "PROMPT_GUARD_API_KEY")
    Set-SecretVersion "LLAMA_GUARD_API_KEY" (Get-EnvValue "LLAMA_GUARD_API_KEY")
    Set-SecretVersion "LANGFUSE_SECRET_KEY" (Get-EnvValue "LANGFUSE_SECRET_KEY")
    Set-SecretVersion "LANGFUSE_PUBLIC_KEY" (Get-EnvValue "LANGFUSE_PUBLIC_KEY")
    Set-SecretVersion "EAGG_SECRET_KEY" ([System.Guid]::NewGuid().ToString())

    Write-Host "Done: Secrets" -ForegroundColor Green
    Write-Host ""
}

# ============================== 4. OPA DEPLOY ================================

if ($runOpa) {
    Write-Host "--- 4) OPA deploy ---" -ForegroundColor Yellow

    docker build -f docker/opa/Dockerfile -t "$ImageBase/eagg-opa:latest" .
    Invoke-Checked "docker build (OPA)"
    docker push "$ImageBase/eagg-opa:latest"
    Invoke-Checked "docker push (OPA)"

    gcloud run deploy $OpaServiceName `
        --image "$ImageBase/eagg-opa:latest" `
        --region $Region --project $ProjectId `
        --port 8181 --min-instances 0 --max-instances 2 --memory 256Mi `
        --allow-unauthenticated
    Invoke-Checked "gcloud run deploy (OPA)"

    $OpaUrl = Get-ServiceUrl $OpaServiceName
    Write-Host "  OPA URL: $OpaUrl"
    Write-Host "Done: OPA deploy" -ForegroundColor Green
    Write-Host ""
}

# ============================== 5. BACKEND DEPLOY ============================

if ($runBackend) {
    Write-Host "--- 5) Backend deploy ---" -ForegroundColor Yellow

    if (-not $OpaUrl) {
        $OpaUrl = Get-ServiceUrl $OpaServiceName
        if (-not $OpaUrl) { throw "OPA service '$OpaServiceName' isn't deployed yet - run section 4 first." }
        Write-Host "  Using already-deployed OPA URL: $OpaUrl"
    }

    docker build -f docker/backend/Dockerfile -t "$ImageBase/eagg-backend:latest" .
    Invoke-Checked "docker build (backend)"
    docker push "$ImageBase/eagg-backend:latest"
    Invoke-Checked "docker push (backend)"

    $envVars = @(
        "APP_ENV=production",
        "OTEL_ENABLED=false",
        "PROMETHEUS_ENABLED=false",
        "GEMINI_PROJECT_ID=$ProjectId",
        "GEMINI_LOCATION=$Region",
        "GOOGLE_DLP_PROJECT_ID=$ProjectId",
        "OPA_SERVER_URL=$OpaUrl",
        "PROMPT_GUARD_API_BASE_URL=https://router.huggingface.co/hf-inference/models/meta-llama/Llama-Prompt-Guard-2-86M",
        "PROMPT_GUARD_MODEL=meta-llama/Llama-Prompt-Guard-2-86M",
        "LLAMA_GUARD_API_BASE_URL=https://openrouter.ai/api/v1/chat/completions",
        "LLAMA_GUARD_MODEL=meta-llama/llama-guard-4-12b",
        "LANGFUSE_HOST=https://us.cloud.langfuse.com",
        "ALLOWED_HOSTS=localhost"
    ) -join ","

    $secretVars = @(
        "PROMPT_GUARD_API_KEY=PROMPT_GUARD_API_KEY:latest",
        "LLAMA_GUARD_API_KEY=LLAMA_GUARD_API_KEY:latest",
        "LANGFUSE_SECRET_KEY=LANGFUSE_SECRET_KEY:latest",
        "LANGFUSE_PUBLIC_KEY=LANGFUSE_PUBLIC_KEY:latest",
        "SECRET_KEY=EAGG_SECRET_KEY:latest"
    ) -join ","

    gcloud run deploy $BackendServiceName `
        --image "$ImageBase/eagg-backend:latest" `
        --region $Region --project $ProjectId `
        --port 8000 --min-instances 0 --max-instances 1 --memory 512Mi `
        --allow-unauthenticated `
        --service-account $BackendSaEmail `
        --set-env-vars $envVars `
        --set-secrets $secretVars
    Invoke-Checked "gcloud run deploy (backend)"

    $BackendUrl = Get-ServiceUrl $BackendServiceName
    $hostOnly = $BackendUrl -replace '^https://', ''
    gcloud run services update $BackendServiceName --region $Region --project $ProjectId --update-env-vars "ALLOWED_HOSTS=$hostOnly"
    Invoke-Checked "update ALLOWED_HOSTS"

    Write-Host "  Backend URL: $BackendUrl"
    Write-Host "Done: Backend deploy" -ForegroundColor Green
    Write-Host ""
}

# ============================== 6. FRONTEND DEPLOY ===========================

if ($runFrontend) {
    Write-Host "--- 6) Frontend deploy ---" -ForegroundColor Yellow
    Test-CliLogin "firebase" "firebase login:list --json | ConvertFrom-Json | Select-Object -ExpandProperty result" "firebase login"

    if (-not $BackendUrl) {
        $BackendUrl = Get-ServiceUrl $BackendServiceName
        if (-not $BackendUrl) { throw "Backend service '$BackendServiceName' isn't deployed yet - run section 5 first." }
        Write-Host "  Using already-deployed backend URL: $BackendUrl"
    }

    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        Write-Host "  frontend/node_modules missing, running npm install first..."
        Push-Location $FrontendDir
        try { npm install; Invoke-Checked "npm install" } finally { Pop-Location }
    }

    Push-Location $FrontendDir
    try {
        $env:VITE_API_BASE_URL = "$BackendUrl/api/v1"
        npm run build
        Invoke-Checked "npm run build"
    } finally {
        Remove-Item Env:\VITE_API_BASE_URL -ErrorAction SilentlyContinue
        Pop-Location
    }

    firebase deploy --only hosting
    Invoke-Checked "firebase deploy"

    if (-not (Test-Path $FirebaseRc)) { throw ".firebaserc not found - run 'firebase use --add' once before this section." }
    $firebaseProjectId = (Get-Content $FirebaseRc -Raw | ConvertFrom-Json).projects.default
    $FrontendUrl = "https://$firebaseProjectId.web.app"

    gcloud run services update $BackendServiceName --region $Region --project $ProjectId --update-env-vars "ALLOWED_ORIGINS=$FrontendUrl"
    Invoke-Checked "update ALLOWED_ORIGINS"

    Write-Host "  Frontend URL: $FrontendUrl"
    Write-Host "Done: Frontend deploy" -ForegroundColor Green
    Write-Host ""
}

# ============================== 7. VERIFY ====================================

if ($runVerify) {
    Write-Host "--- 7) Verify ---" -ForegroundColor Yellow

    if (-not $BackendUrl) { $BackendUrl = Get-ServiceUrl $BackendServiceName }

    if ($BackendUrl) {
        Write-Host "  Health check:"
        curl.exe "$BackendUrl/api/v1/health"
        Write-Host ""
        Write-Host "  Sample chat request:"
        curl.exe -X POST "$BackendUrl/api/v1/chat" -H "Content-Type: application/json" -d '{"messages":[{"role":"user","content":"What is the capital of France?"}]}'
        Write-Host ""
    } else {
        Write-Host "  Backend isn't deployed yet, skipping health check."
    }

    Write-Host "Done: Verify" -ForegroundColor Green
    Write-Host ""
}

# ============================== SUMMARY ======================================

Write-Host "=== Deployment script finished ===" -ForegroundColor Cyan
if ($OpaUrl)      { Write-Host "OPA:      $OpaUrl" }
if ($BackendUrl)  { Write-Host "Backend:  $BackendUrl" }
if ($FrontendUrl) { Write-Host "Frontend: $FrontendUrl" }
