<#
Shared HTTP readiness-checking helpers — dot-sourced by both
scripts/start-dev.ps1 and scripts/seed-policy-packs.ps1, so the polling
logic (and its tuning — see the comment on Test-Http) lives in one place.
#>

function Wait-ForHttp {
    param([string]$Url, [int]$TimeoutSeconds, [string]$Label)
    $elapsed = 0
    while ($elapsed -lt $TimeoutSeconds) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) { return $true }
        } catch {}
        Start-Sleep -Seconds 2
        $elapsed += 2
    }
    Write-Warning "$Label did not become healthy within ${TimeoutSeconds}s"
    return $false
}

function Test-Http {
    # Two attempts, 5s each — starting several dev services back-to-back
    # causes enough transient system load that a single tight-timeout check
    # can false-negative on an already-healthy service, launching a
    # redundant duplicate process (this bit us once — see git history).
    param([string]$Url)
    for ($attempt = 1; $attempt -le 2; $attempt++) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) { return $true }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    return $false
}
